"""Graph assembly: T-box, curated labels, generated zone individuals and labels, hidden labels, version. Pure, no I/O."""
from __future__ import annotations

import hashlib
from collections.abc import Collection, Mapping
from dataclasses import dataclass

import rdflib
from rdflib import OWL, RDF, XSD, Literal, URIRef
from rdflib.compare import to_canonical_graph
from rdflib.namespace import SKOS

from modules.dalila_ontology.abox import ImportFacts
from modules.dalila_ontology.contract import INDIVIDUALS, NAMESPACE
from modules.dalila_ontology.normalize import normalize_label
from modules.dalila_ontology.vocabulary import Entry, Vocabulary, tbox_graph

ONTOLOGY = URIRef(NAMESPACE.removesuffix("#"))
_LABEL_PROPERTIES = (SKOS.prefLabel, SKOS.altLabel)


def _dal(name: str) -> URIRef:
    return URIRef(NAMESPACE + name)


@dataclass(frozen=True)
class GraphCounts:
    triples: int
    zones: int
    zones_unnamed: int
    labels_generated: int
    labels_skipped: int
    amenity_ids_unmapped: int
    service_categories_unmapped: int


@dataclass(frozen=True)
class BuiltGraph:
    graph: rdflib.Graph
    version: str
    counts: GraphCounts


def _add_entry_labels(graph: rdflib.Graph, subject: URIRef, entry: Entry) -> None:
    for lang, text in entry.pref.items():
        graph.add((subject, SKOS.prefLabel, Literal(text, lang=lang)))
    for lang, values in entry.alt.items():
        for text in values:
            graph.add((subject, SKOS.altLabel, Literal(text, lang=lang)))


def _version_of(graph: rdflib.Graph) -> str:
    """SHA-256 of the sorted N-Triples of the canonical graph (blank nodes get stable names)."""
    canonical = to_canonical_graph(graph)
    lines = sorted(line for line in canonical.serialize(format="nt").splitlines() if line.strip())
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def build_graph(vocabulary: Vocabulary, facts: ImportFacts, amenity_kinds: Mapping[int, str],
                service_categories: Collection[str]) -> BuiltGraph:
    graph = tbox_graph()
    graph.bind("dal", NAMESPACE)
    graph.bind("skos", SKOS)
    owners: dict[str, set[URIRef]] = {}  # normalized curated label -> resources that carry it

    def claim(subject: URIRef, entry: Entry) -> None:
        for text in (*entry.pref.values(), *(t for values in entry.alt.values() for t in values)):
            owners.setdefault(normalize_label(text), set()).add(subject)

    for name, entry in vocabulary.classes.items():
        _add_entry_labels(graph, _dal(name), entry)
        claim(_dal(name), entry)
    for name, entry in vocabulary.properties.items():
        _add_entry_labels(graph, _dal(name), entry)
        claim(_dal(name), entry)

    kind_nodes: dict[str, URIRef] = {}      # tool kind -> curated Infrastructure/Utility individual
    class_of: dict[URIRef, str] = {}
    service_nodes: dict[str, URIRef] = {}   # service category -> curated Service individual
    for slug, entry in vocabulary.individuals.items():
        class_name = entry.class_name
        if class_name == "Service":
            node = URIRef(f"{INDIVIDUALS}service/{slug}")
            graph.add((node, _dal("serviceCategory"), Literal(entry.service_category)))
            service_nodes[entry.service_category or slug] = node
        else:
            node = URIRef(f"{INDIVIDUALS}kind/{slug}")
            graph.add((node, _dal("toolKind"), Literal(entry.tool_kind)))
            kind_nodes[entry.tool_kind or slug] = node
            class_of[node] = class_name
        graph.add((node, RDF.type, OWL.NamedIndividual))
        graph.add((node, RDF.type, _dal(class_name)))
        _add_entry_labels(graph, node, entry)
        claim(node, entry)

    skipped = 0
    generated: set[tuple[URIRef, URIRef, str, str]] = set()  # (subject, property, text, lang)
    seen_generated: set[tuple[URIRef, str, str]] = set()      # (subject, normalized, lang)

    def add_generated(subject: URIRef, prop: URIRef, text: str | None, lang: str) -> bool:
        """Add a data-derived label unless blank or in conflict. Returns True when the text is a real label of the resource (kept or in conflict)."""
        nonlocal skipped
        label = (text or "").strip()
        if not label:
            return False
        normalized = normalize_label(label)
        if not normalized:
            skipped += 1
            return False
        if owners.get(normalized):
            skipped += 1  # a curated word of another resource, or one the target already has
            return True
        if (subject, normalized, lang) not in seen_generated:
            seen_generated.add((subject, normalized, lang))
            generated.add((subject, prop, label, lang))
        return True

    unnamed = 0
    unmapped_amenities: set[int] = set()
    unmapped_categories: set[str] = set()
    categories = set(service_categories)
    for zone in sorted(facts.zones, key=lambda z: z.code):
        node = URIRef(f"{INDIVIDUALS}zone/{zone.code}")
        graph.add((node, RDF.type, OWL.NamedIndividual))
        graph.add((node, RDF.type, _dal("Zone")))
        graph.add((node, _dal("zoneCode"), Literal(zone.code, datatype=XSD.integer)))
        named = add_generated(node, SKOS.prefLabel, zone.name_fr, "fr")
        named = add_generated(node, SKOS.prefLabel, zone.name_ar, "ar") or named
        if not named:
            unnamed += 1
        for amenity in zone.amenities:
            kind = amenity_kinds.get(amenity.amenity_id)
            target = kind_nodes.get(kind) if kind is not None else None
            if target is None:
                unmapped_amenities.add(amenity.amenity_id)
                continue
            link = _dal("hasInfrastructureInfo" if class_of[target] == "Infrastructure" else "hasUtilityInfo")
            graph.add((node, link, target))
            graph.add((target, _dal("amenityId"), Literal(amenity.amenity_id, datatype=XSD.integer)))
            add_generated(target, SKOS.altLabel, amenity.label_fr, "fr")
            add_generated(target, SKOS.altLabel, amenity.label_ar, "ar")
        for category in zone.service_categories:
            target = service_nodes.get(category) if category in categories else None
            if target is None:
                unmapped_categories.add(category)
                continue
            graph.add((node, _dal("hasServiceInfo"), target))

    for subject, prop, text, lang in sorted(generated, key=lambda t: (str(t[0]), str(t[1]), t[2], t[3])):
        graph.add((subject, prop, Literal(text, lang=lang)))

    # one hidden label per distinct normalized label, tagged like its source (classes and individuals only)
    for subject in set(graph.subjects(RDF.type, OWL.Class)) | set(graph.subjects(RDF.type, OWL.NamedIndividual)):
        for prop in _LABEL_PROPERTIES:
            for label in list(graph.objects(subject, prop)):
                if isinstance(label, Literal):
                    graph.add((subject, SKOS.hiddenLabel, Literal(normalize_label(str(label)), lang=label.language)))

    version = _version_of(graph)
    graph.add((ONTOLOGY, OWL.versionInfo, Literal(version)))
    if facts.source_import_run:
        graph.add((ONTOLOGY, _dal("sourceImportRun"), Literal(facts.source_import_run)))

    counts = GraphCounts(
        triples=len(graph), zones=len(facts.zones), zones_unnamed=unnamed, labels_generated=len(generated),
        labels_skipped=skipped, amenity_ids_unmapped=len(unmapped_amenities),
        service_categories_unmapped=len(unmapped_categories),
    )
    return BuiltGraph(graph=graph, version=version, counts=counts)
