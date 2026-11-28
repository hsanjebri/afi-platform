"""dalila_ontology service: build, check and load the concept graph; read it back through guarded queries.

Logs carry event names, reason codes and counts only, never a label or a query text.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path

from rdflib import Graph, Literal

from kernel.health import ModuleHealth
from modules.dalila_ontology import reasoner as reasoner_module
from modules.dalila_ontology.abox import FactsReader, read_facts
from modules.dalila_ontology.adapters import TripleStore
from modules.dalila_ontology.adapters.fuseki import FusekiStore
from modules.dalila_ontology.adapters.memory import MemoryStore
from modules.dalila_ontology.contract import (
    CLASSES, GRAPH_IRI, MAX_ROWS, NAMESPACE, AskResult, Concept, ConceptMatch, ConsistencyReport, Label,
    LoadReport, OntologyChanged, OntologyError, OntologyInconsistent, OntologyVersion, SelectResult,
    StoreUnavailable,
)
from modules.dalila_ontology.graph import ONTOLOGY, BuiltGraph, build_graph
from modules.dalila_ontology.normalize import normalize_label
from modules.dalila_ontology.settings import DalilaOntologySettings, get_ontology_settings
from modules.dalila_ontology.sparql import prepare
from modules.dalila_ontology.vocabulary import load_vocabulary
from modules.dalila_tools import contract as tools

log = logging.getLogger(__name__)

Reasoner = Callable[[Graph], ConsistencyReport]

PAGE_ROWS = 500
_QUERIES = Path(__file__).with_name("queries")
_PREFIXES = (
    "PREFIX skos: <http://www.w3.org/2004/02/skos/core#>\n"
    "PREFIX owl: <http://www.w3.org/2002/07/owl#>\n"
    f"PREFIX dal: <{NAMESPACE}>\n"
)
_CLASS_LIST = ", ".join(f"<{iri}>" for iri in CLASSES)
_CLASS_VALUES = " ".join(f"<{iri}>" for iri in CLASSES)
_VERSION_QUERY = _PREFIXES + (
    f"SELECT ?version ?run WHERE {{ <{ONTOLOGY}> owl:versionInfo ?version . "
    f"OPTIONAL {{ <{ONTOLOGY}> dal:sourceImportRun ?run }} }} LIMIT 2"
)
_CONCEPT_ROWS = _PREFIXES + f"""SELECT DISTINCT ?iri ?kind ?lang ?label WHERE {{
  {{ VALUES ?iri {{ {_CLASS_VALUES} }} ?iri a owl:Class . BIND("class" AS ?kind) BIND("" AS ?lang) BIND("" AS ?label) }}
  UNION {{ ?iri a owl:NamedIndividual ; a ?cls . FILTER(?cls IN ({_CLASS_LIST}))
    BIND("individual" AS ?kind) BIND("" AS ?lang) BIND(STR(?cls) AS ?label) }}
  UNION {{ ?iri skos:prefLabel ?l . BIND("pref" AS ?kind) BIND(LANG(?l) AS ?lang) BIND(STR(?l) AS ?label) }}
  UNION {{ ?iri skos:altLabel ?l . BIND("alt" AS ?kind) BIND(LANG(?l) AS ?lang) BIND(STR(?l) AS ?label) }}
  UNION {{ ?iri dal:zoneCode ?l . BIND("zone_code" AS ?kind) BIND("" AS ?lang) BIND(STR(?l) AS ?label) }}
  UNION {{ ?iri dal:toolKind ?l . BIND("tool_kind" AS ?kind) BIND("" AS ?lang) BIND(STR(?l) AS ?label) }}
  UNION {{ ?iri dal:serviceCategory ?l . BIND("service_category" AS ?kind) BIND("" AS ?lang) BIND(STR(?l) AS ?label) }}
  UNION {{ ?iri dal:amenityId ?l . BIND("amenity_id" AS ?kind) BIND("" AS ?lang) BIND(STR(?l) AS ?label) }}
}} ORDER BY ?iri ?kind ?lang ?label"""

_memory_store: MemoryStore | None = None
_memory_lock = threading.Lock()


def store() -> TripleStore:
    """The process-wide in-memory store, or a Fuseki store, as the settings say."""
    global _memory_store
    settings = get_ontology_settings()
    if settings.store == "memory":
        with _memory_lock:
            if _memory_store is None:
                _memory_store = MemoryStore()
            return _memory_store
    return FusekiStore(settings.fuseki_url, settings.query_timeout_s, settings.load_timeout_s,
                       settings.health_timeout_s)


_open_store = store  # the `store` keyword of the functions below shadows the name


def _default_reasoner(graph: Graph) -> ConsistencyReport:
    settings = get_ontology_settings()
    return reasoner_module.check_consistency(
        graph, timeout_s=settings.reasoner_timeout_s, memory_mb=settings.reasoner_memory_mb)


def _assemble(reader: FactsReader | None) -> BuiltGraph:
    facts = read_facts(reader)
    return build_graph(load_vocabulary(), facts, tools.amenity_kinds(), tools.service_categories())


def _checked(reader: FactsReader | None, reasoner: Reasoner | None) -> tuple[BuiltGraph, ConsistencyReport]:
    try:
        built = _assemble(reader)
        report = (reasoner or _default_reasoner)(built.graph)
    except OntologyError as error:
        log.warning("ontology_build_failed reason=%s", error.reason)
        raise
    log.info("ontology_checked consistent=%s triples=%d zones=%d", report.consistent, built.counts.triples,
             built.counts.zones)
    return built, report


def check(*, reader: FactsReader | None = None, reasoner: Reasoner | None = None) -> ConsistencyReport:
    """Build the graph and ask the reasoner; nothing is written."""
    return _checked(reader, reasoner)[1]


def rebuild(*, store: TripleStore | None = None, reader: FactsReader | None = None,
            reasoner: Reasoner | None = None) -> LoadReport:
    """Read facts, build, check with the reasoner, then replace the stored graph with one write."""
    built, report = _checked(reader, reasoner)
    if not report.consistent:
        log.warning("ontology_inconsistent loaded=false")
        raise OntologyInconsistent("inconsistent")
    target = store if store is not None else _open_store()
    try:
        target.replace_graph(GRAPH_IRI, built.graph.serialize(format="nt", encoding="utf-8"))
    except OntologyError as error:
        log.warning("ontology_write_failed reason=%s loaded=false", error.reason)
        raise
    counts = built.counts
    log.info("ontology_loaded version=%s triples=%d zones=%d labels_generated=%d labels_skipped=%d loaded=true",
             built.version[:12], counts.triples, counts.zones, counts.labels_generated, counts.labels_skipped)
    return LoadReport(
        version=built.version, triples=counts.triples, zones=counts.zones, zones_unnamed=counts.zones_unnamed,
        labels_generated=counts.labels_generated, labels_skipped=counts.labels_skipped,
        amenity_ids_unmapped=counts.amenity_ids_unmapped,
        service_categories_unmapped=counts.service_categories_unmapped, consistency=report, loaded=True)


def _version_from(result: SelectResult | AskResult) -> OntologyVersion | None:
    if not isinstance(result, SelectResult) or not result.rows:
        return None
    row = result.rows[0]
    run = row.get("run")
    return OntologyVersion(sha256=row["version"].value, source_import_run=run.value if run else None)


def version(*, store: TripleStore | None = None) -> OntologyVersion | None:
    """The loaded graph's version, or None when nothing is loaded."""
    target = store if store is not None else _open_store()
    return _version_from(target.query_internal(prepare(_VERSION_QUERY)))


def select(query: str, bindings: dict[str, str | int] | None = None, *,
           store: TripleStore | None = None) -> SelectResult | AskResult:
    """Guarded read-only SELECT or ASK; at most MAX_ROWS rows."""
    prepared = prepare(query, bindings)
    target = store if store is not None else _open_store()
    return target.query(prepared, max_rows=MAX_ROWS)


def match_label(text: str, *, store: TripleStore | None = None) -> list[ConceptMatch]:
    """Concepts whose normalized hidden label equals the normalized text, sorted by IRI."""
    normalized = normalize_label(text)
    if not normalized:
        return []
    query = _PREFIXES + (
        "SELECT DISTINCT ?iri ?cls WHERE { ?iri skos:hiddenLabel ?l . "
        f"FILTER(STR(?l) = {Literal(normalized).n3()}) "
        f"OPTIONAL {{ ?iri a ?cls . FILTER(?cls IN ({_CLASS_LIST})) }} }} ORDER BY ?iri ?cls"
    )
    target = store if store is not None else _open_store()
    result = target.query(prepare(query), max_rows=MAX_ROWS)
    matches: dict[str, ConceptMatch] = {}
    if isinstance(result, SelectResult):
        for row in result.rows:
            iri = row["iri"].value
            if iri in matches:
                continue
            if iri in CLASSES:
                matches[iri] = ConceptMatch(iri=iri, kind="class", class_iri=None)
            else:
                cls = row.get("cls")
                matches[iri] = ConceptMatch(iri=iri, kind="individual", class_iri=cls.value if cls else None)
    return sorted(matches.values(), key=lambda m: m.iri)


def _enumerate(target: TripleStore) -> list[Concept]:
    rows = []
    offset = 0
    while True:
        page = prepare(f"{_CONCEPT_ROWS} LIMIT {PAGE_ROWS} OFFSET {offset}")
        result = target.query_internal(page)
        if not isinstance(result, SelectResult):
            raise StoreUnavailable("bad_response")
        rows.extend(result.rows)
        if len(result.rows) < PAGE_ROWS:
            break
        offset += PAGE_ROWS
    grouped: dict[str, dict] = {}
    for row in rows:
        entry = grouped.setdefault(row["iri"].value, {
            "kind": None, "class_iri": None, "pref": {}, "alt": [], "zone": None, "tool": None, "service": None,
            "amenities": [],
        })
        kind = row["kind"].value
        label = row["label"].value if "label" in row else ""
        lang = row["lang"].value if "lang" in row else ""
        if kind == "class":
            entry["kind"] = "class"
        elif kind == "individual":
            entry["kind"], entry["class_iri"] = "individual", label
        elif kind == "pref":
            entry["pref"][lang] = label
        elif kind == "alt":
            entry["alt"].append(Label(text=label, lang=lang or None))
        elif kind == "zone_code":
            entry["zone"] = int(label)
        elif kind == "tool_kind":
            entry["tool"] = label
        elif kind == "service_category":
            entry["service"] = label
        elif kind == "amenity_id":
            entry["amenities"].append(int(label))
    return [
        Concept(iri=iri, kind=e["kind"], class_iri=e["class_iri"], pref_labels=e["pref"], alt_labels=e["alt"],
                zone_code=e["zone"], tool_kind=e["tool"], service_category=e["service"],
                amenity_ids=sorted(e["amenities"]))
        for iri, e in grouped.items() if e["kind"] is not None
    ]


def concepts(*, store: TripleStore | None = None) -> list[Concept]:
    """Every class and individual with all labels, paged over rows and bracketed by the loaded version."""
    target = store if store is not None else _open_store()
    for _attempt in range(2):
        before = version(store=target)
        found = _enumerate(target)
        if version(store=target) == before:
            return found
    log.warning("ontology_changed_during_enumeration")
    raise OntologyChanged("ontology_changed")


def health(*, store: TripleStore | None = None, settings: DalilaOntologySettings | None = None) -> ModuleHealth:
    """One bounded call: `ok` when the store answers (loaded or not), `degraded` when it does not."""
    settings = settings or get_ontology_settings()
    try:
        target = store if store is not None else _open_store()
        loaded = _version_from(target.query_internal(prepare(_VERSION_QUERY), timeout_s=settings.health_timeout_s))
    except OntologyError as error:
        return ModuleHealth(module="dalila_ontology", status="degraded", db_schema=None,
                            details={"store": settings.store, "error": error.reason})
    return ModuleHealth(module="dalila_ontology", status="ok", db_schema=None, details={
        "store": settings.store, "loaded": loaded is not None,
        "version": loaded.sha256[:12] if loaded else None})


def verify_same_concept(*, store: TripleStore | None = None) -> bool:
    """The Done-when: one query ties the Arabizi, French, English and Arabic words for a plot to dal:Lot."""
    query = (_QUERIES / "same_concept.rq").read_text(encoding="utf-8")
    result = select(query, store=store)
    if not isinstance(result, SelectResult) or len(result.rows) != 1:
        return False
    row = result.rows[0]
    return row["concept"].value == NAMESPACE + "Lot" and row["words"].value == "4"
