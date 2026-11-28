import logging
import time

import pytest
from rdflib import OWL, RDF
from rdflib.namespace import SKOS

from modules.dalila_ontology import service
from modules.dalila_ontology.abox import ImportFacts, ZoneFacts
from modules.dalila_ontology.adapters.fuseki import FusekiStore
from modules.dalila_ontology.adapters.memory import MemoryStore
from modules.dalila_ontology.contract import (
    CLASSES, GRAPH_IRI, INDIVIDUALS, NAMESPACE, AskResult, ConsistencyReport, ImportChanged, OntologyChanged,
    OntologyInconsistent, QueryRefused, ReasonerUnavailable, SelectResult, StoreUnavailable,
)
from modules.dalila_ontology.graph import build_graph
from modules.dalila_ontology.settings import DalilaOntologySettings
from modules.dalila_ontology.tests.fake_fuseki import FakeFuseki, Reply
from modules.dalila_ontology.vocabulary import load_vocabulary
from modules.dalila_tools import contract as tools

LOT = NAMESPACE + "Lot"


class FakeReader:
    def __init__(self, names=("Zone Fake Alpha", "Zone Fake Beta"), runs=("run-1",)):
        self._names = names
        self._runs = list(runs)

    def import_run(self):
        return self._runs.pop(0) if len(self._runs) > 1 else self._runs[0]

    def zones(self):
        return [ZoneFacts(code=i + 1, name_fr=n, name_ar=None, amenities=(), service_categories=())
                for i, n in enumerate(self._names)]


def _verdict(consistent):
    return lambda graph: ConsistencyReport(consistent=consistent, reasoner="hermit", seconds=0.0)


def _loaded(names=("Zone Fake Alpha", "Zone Fake Beta")):
    store = MemoryStore()
    service.rebuild(store=store, reader=FakeReader(names), reasoner=_verdict(True))
    return store


def test_inconsistent_graph_is_never_written():
    store = _loaded()
    before = service.version(store=store)
    with pytest.raises(OntologyInconsistent):
        service.rebuild(store=store, reader=FakeReader(("Zone Fake Gamma",)), reasoner=_verdict(False))
    assert service.version(store=store) == before


def test_reasoner_unavailable_writes_nothing():
    store = _loaded()
    before = service.version(store=store)

    def broken(graph):
        raise ReasonerUnavailable("java_missing")

    with pytest.raises(ReasonerUnavailable):
        service.rebuild(store=store, reader=FakeReader(("Zone Fake Gamma",)), reasoner=broken)
    assert service.version(store=store) == before
    empty = MemoryStore()
    with pytest.raises(ReasonerUnavailable):
        service.rebuild(store=empty, reader=FakeReader(), reasoner=broken)
    assert service.version(store=empty) is None


def test_import_changed_writes_nothing():
    store = _loaded()
    before = service.version(store=store)
    # run id differs on every read: both attempts see a commit
    reader = FakeReader(("Zone Fake Gamma",), runs=("a", "b", "c", "d"))
    with pytest.raises(ImportChanged):
        service.rebuild(store=store, reader=reader, reasoner=_verdict(True))
    assert service.version(store=store) == before


def test_store_failure_reports_not_loaded(caplog):
    class Failing(MemoryStore):
        def replace_graph(self, graph_iri, ntriples):
            raise StoreUnavailable("unreachable")

    store = Failing()
    with caplog.at_level(logging.INFO), pytest.raises(StoreUnavailable):
        service.rebuild(store=store, reader=FakeReader(), reasoner=_verdict(True))
    assert "loaded=false" in caplog.text and "loaded=true" not in caplog.text
    assert service.version(store=store) is None


def test_rebuild_twice_same_version():
    store = MemoryStore()
    first = service.rebuild(store=store, reader=FakeReader(), reasoner=_verdict(True))
    second = service.rebuild(store=store, reader=FakeReader(), reasoner=_verdict(True))
    assert first.loaded and first.version == second.version
    loaded = service.version(store=store)
    assert loaded.sha256 == first.version and loaded.source_import_run == "run-1"
    assert first.zones == 2 and first.triples > 0


def test_check_writes_nothing_and_reports():
    report = service.check(reader=FakeReader(), reasoner=_verdict(False))
    assert report.consistent is False


@pytest.mark.parametrize("text", ["9at3a", "9AT3A", "ارض", "أرض", "Terrain"])
def test_match_label_variants(text):
    store = _loaded()
    matches = service.match_label(text, store=store)
    assert [m.iri for m in matches] == [LOT]
    assert matches[0].kind == "class" and matches[0].class_iri is None


def test_match_label_empty_and_individual():
    store = _loaded()
    assert service.match_label("", store=store) == []
    assert service.match_label("   ", store=MemoryStore()) == []
    found = service.match_label("zone fake alpha", store=store)
    assert [(m.iri, m.kind, m.class_iri) for m in found] == [(INDIVIDUALS + "zone/1", "individual", NAMESPACE + "Zone")]


def test_zones_sharing_a_name_both_keep_the_label():
    store = _loaded(("Zone Fake Twin", "Zone Fake Twin"))
    found = service.match_label("zone fake twin", store=store)
    assert [m.iri for m in found] == [INDIVIDUALS + "zone/1", INDIVIDUALS + "zone/2"]
    assert all(m.kind == "individual" and m.class_iri == NAMESPACE + "Zone" for m in found)


def test_concepts_lists_nine_classes_and_individuals():
    store = _loaded()
    found = {c.iri: c for c in service.concepts(store=store)}
    assert all(found[iri].kind == "class" and found[iri].class_iri is None for iri in CLASSES)
    zone = found[INDIVIDUALS + "zone/1"]
    assert zone.kind == "individual" and zone.class_iri == NAMESPACE + "Zone" and zone.zone_code == 1
    assert zone.pref_labels == {"fr": "Zone Fake Alpha"}
    lot = found[LOT]
    assert lot.pref_labels["fr"] and any(l.text == "terrain" and l.lang == "fr" for l in lot.alt_labels)
    assert any(c.tool_kind for c in found.values()) and any(c.service_category for c in found.values())
    assert service.concepts(store=MemoryStore()) == []


class CountingStore:
    """Wraps a store; counts internal queries and rows, optionally runs a hook before each one."""

    def __init__(self, inner, hook=None):
        self.inner, self.hook, self.calls, self.rows = inner, hook, [], 0

    def query_internal(self, prepared, *, timeout_s=None):
        self.calls.append(prepared.text)
        if self.hook:
            self.hook(self)
        result = self.inner.query_internal(prepared, timeout_s=timeout_s)
        self.rows += len(result.rows) if isinstance(result, SelectResult) else 0
        return result

    def __getattr__(self, name):
        return getattr(self.inner, name)


def _expected(graph):
    out = {}
    for subject in set(graph.subjects(RDF.type, OWL.NamedIndividual)) | {s for s in graph.subjects(RDF.type, OWL.Class) if str(s) in CLASSES}:
        prefs = {(o.language or "", str(o)) for o in graph.objects(subject, SKOS.prefLabel)}
        alts = {(o.language or "", str(o)) for o in graph.objects(subject, SKOS.altLabel)}
        out[str(subject)] = (prefs, alts)
    return out


def test_concepts_complete_past_page_and_row_cap():
    names = tuple(f"Zone Fake {i}" for i in range(1201))
    facts = ImportFacts(zones=tuple(
        ZoneFacts(code=i + 1, name_fr=n, name_ar=f"منطقة {i}", amenities=(), service_categories=())
        for i, n in enumerate(names)), source_import_run="run-1")
    built = build_graph(load_vocabulary(), facts, tools.amenity_kinds(), tools.service_categories())
    inner = MemoryStore()
    inner.replace_graph(GRAPH_IRI, built.graph.serialize(format="nt", encoding="utf-8"))
    store = CountingStore(inner)
    found = service.concepts(store=store)
    expected = _expected(built.graph)
    assert {c.iri for c in found} == set(expected)
    assert sum(c.zone_code is not None for c in found) == 1201
    for concept in found:
        prefs, alts = expected[concept.iri]
        assert {(lang, text) for lang, text in concept.pref_labels.items()} == prefs
        assert {(l.lang or "", l.text) for l in concept.alt_labels} == alts
    assert store.rows > 1000
    assert sum("OFFSET" in call for call in store.calls) >= 3


def _two_graphs():
    first = build_graph(load_vocabulary(), ImportFacts(zones=(), source_import_run="run-1"), {}, ()).graph
    zone = ZoneFacts(code=9, name_fr="Zone Fake Other", name_ar=None, amenities=(), service_categories=())
    second = build_graph(load_vocabulary(), ImportFacts(zones=(zone,), source_import_run="run-1"), {}, ()).graph
    return first, second


def test_concepts_retries_once_then_raises_when_version_changes():
    first, second = _two_graphs()
    inner = MemoryStore()
    inner.replace_graph(GRAPH_IRI, first.serialize(format="nt", encoding="utf-8"))
    flip = {"graphs": [first, second], "i": 0}

    def hook(store):
        if "OFFSET 0" in store.calls[-1]:  # a different graph is loaded while the first page is read
            flip["i"] += 1
            inner.replace_graph(GRAPH_IRI, flip["graphs"][flip["i"] % 2].serialize(format="nt", encoding="utf-8"))

    store = CountingStore(inner, hook)
    with pytest.raises(OntologyChanged):
        service.concepts(store=store)
    assert sum("owl:versionInfo" in call for call in store.calls) == 4  # two brackets: one retry
    assert sum("OFFSET 0" in call for call in store.calls) == 2


def test_concepts_one_change_is_retried_and_succeeds():
    first, second = _two_graphs()
    inner = MemoryStore()
    inner.replace_graph(GRAPH_IRI, first.serialize(format="nt", encoding="utf-8"))
    state = {"done": False}

    def hook(store):
        if "OFFSET 0" in store.calls[-1] and not state["done"]:
            state["done"] = True
            inner.replace_graph(GRAPH_IRI, second.serialize(format="nt", encoding="utf-8"))

    found = service.concepts(store=CountingStore(inner, hook))
    assert {c.iri for c in found} >= set(CLASSES)


def test_select_refuses_update_and_from():
    store = _loaded()
    with pytest.raises(QueryRefused):
        service.select("INSERT DATA { <urn:a> <urn:b> <urn:c> }", store=store)
    with pytest.raises(QueryRefused):
        service.select("SELECT * FROM <urn:g> WHERE { ?s ?p ?o }", store=store)
    ok = service.select("ASK { ?s ?p ?o }", store=store)
    assert isinstance(ok, AskResult) and ok.value is True
    rows = service.select("SELECT ?s WHERE { ?s ?p ?o }", store=store)
    assert isinstance(rows, SelectResult) and len(rows.rows) == 1000 and rows.truncated


def test_health_ok_loaded_and_empty_degraded_unreachable():
    settings = DalilaOntologySettings(store="memory", health_timeout_s=0.5)
    loaded = service.health(store=_loaded(), settings=settings)
    assert loaded.status == "ok" and loaded.module == "dalila_ontology" and loaded.details["loaded"] is True
    assert len(loaded.details["version"]) == 12
    empty = service.health(store=MemoryStore(), settings=settings)
    assert empty.status == "ok" and empty.details["loaded"] is False and empty.details["version"] is None
    fake = FakeFuseki().start()
    dead = FusekiStore(fake.base_url, 1, 1, 0.5)
    fake.stop()  # nothing listens on that port any more
    down = service.health(store=dead, settings=settings)
    assert down.status == "degraded" and down.details["error"] in ("unreachable", "timeout")


def test_health_degraded_within_the_health_timeout_when_the_store_stalls():
    fake = FakeFuseki(replies=[Reply(delay_s=2.0, body=b'{"boolean": true}')]).start()
    try:
        settings = DalilaOntologySettings(store="fuseki", health_timeout_s=0.3)
        store = FusekiStore(fake.base_url, 10, 10, 10)
        started = time.monotonic()
        health = service.health(store=store, settings=settings)
        elapsed = time.monotonic() - started
        assert health.status == "degraded" and health.details["error"] == "timeout"
        assert elapsed < 1.0
        assert len(fake.requests) == 1  # one call, never ping then version
    finally:
        fake.stop()


def test_logs_never_carry_label_or_query_text(caplog):
    word = "SENTINELWORDQQQ"
    store = MemoryStore()
    with caplog.at_level(logging.DEBUG):
        service.rebuild(store=store, reader=FakeReader((word,)), reasoner=_verdict(True))
        with pytest.raises(OntologyInconsistent):
            service.rebuild(store=store, reader=FakeReader((word,)), reasoner=_verdict(False))
        with pytest.raises(QueryRefused) as refused:
            service.select(f"INSERT DATA {{ <urn:a> <urn:b> \"{word}\" }}", store=store)
        service.match_label(word, store=store)
        service.concepts(store=store)
    assert word.lower() not in caplog.text.lower()
    assert word not in str(refused.value)


