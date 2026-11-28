import logging

import pytest
from pydantic import ValidationError

from modules.dalila_ontology.contract import INDIVIDUALS, Concept, Label, StoreUnavailable
from modules.dalila_semantic import sync
from modules.dalila_semantic.contract import CONCEPT_COLLECTION
from modules.dalila_semantic.ports import StateUnavailable
from modules.dalila_semantic.tests.fakes import (
    FAKE_EMAIL, FAKE_PHONE, VERSION_A, VERSION_B, FakeOntology, FakeRetrieval, FakeStateStore, concept,
    failing_redact, index_state, make_ports, version,
)
from modules.inference.contract import InferenceError
from modules.retrieval.contract import StoreError


def _run(concepts, *, retrieval=None, state=None, ontology=None, force=False, **kw):
    ontology = ontology or FakeOntology([(version(), concepts, {})])
    retrieval = retrieval or FakeRetrieval()
    state = state or FakeStateStore()
    ports = make_ports(ontology=ontology, retrieval=retrieval, state=state, **kw)
    return sync.sync_concepts(force=force, ports=ports), retrieval, state, ontology


def _individual(slug: str, labels: dict[str, str], alt=()) -> Concept:
    return Concept(iri=INDIVIDUALS + slug, kind="individual", class_iri=None, pref_labels=labels,
                   alt_labels=[Label(text=t, lang=lang) for t, lang in alt], zone_code=None, tool_kind=None,
                   service_category=None, amenity_ids=[])


def _docs(retrieval):
    return [doc for batch in retrieval.indexed for doc in batch]


def test_documents_per_concept_and_language():
    lot = concept("Lot", fr="terrain", alt=[("plot", "en"), ("9at3a", None), ("parcelle", "fr")])
    port = _individual("kind/port", {"fr": "port"})
    report, retrieval, state, _ = _run([lot, port])
    docs = {doc.id: doc for doc in _docs(retrieval)}
    assert set(docs) == {"class/Lot@fr", "class/Lot@en", "class/Lot@und", "kind/port@fr"}
    assert docs["class/Lot@fr"].text == "parcelle\nterrain"
    assert docs["class/Lot@und"].text == "9at3a"
    for doc in docs.values():
        assert doc.collection == CONCEPT_COLLECTION and doc.level == "internal"
        assert doc.metadata == {"version": VERSION_A, "iri": doc.source}
        assert doc.citation["iri"] == doc.source
    assert docs["class/Lot@en"].citation["lang"] == "en"
    assert report.status == "indexed" and report.documents == 4 and report.concepts == 2
    assert state.writes[-1].version == VERSION_A and len(state.writes[-1].document_ids) == 4


def test_indexed_labels_are_redacted():
    item = concept("Lot", fr=f"terrain {FAKE_EMAIL}", alt=[(f"plot {FAKE_PHONE}", "fr")])
    report, retrieval, _, _ = _run([item])
    assert report.status == "indexed"
    texts = retrieval.indexed_texts()
    assert texts and all(FAKE_EMAIL not in t and FAKE_PHONE not in t and "99 000 000" not in t for t in texts)


def test_split_labels_never_reach_embedder_as_phone():
    item = concept("Lot", fr="25", alt=[("555", "fr"), ("777", "fr")])
    report, retrieval, _, _ = _run([item])
    assert report.status == "indexed"
    texts = retrieval.indexed_texts()
    assert texts and not any(
        "25" in t and "555" in t and "777" in t for t in texts)
    assert "[PHONE]" in _docs(retrieval)[0].text


def test_title_is_fixed_and_holds_no_data():
    item = concept("Lot", fr="terrain", alt=[("plot", "en")])
    _, retrieval, _, _ = _run([item])
    assert {doc.title for doc in _docs(retrieval)} == {sync.DOCUMENT_TITLE}


def test_redaction_failure_indexes_nothing():
    report, retrieval, state, _ = _run([concept("Lot", fr="terrain")], redact=failing_redact)
    assert report.status == "failed" and report.reason == "redaction_failed"
    assert retrieval.indexed == [] and retrieval.deleted == [] and state.writes == []


def test_label_blank_after_redaction_is_dropped():
    item = concept("Lot", fr="terrain", alt=[("x", "fr")])
    report, retrieval, _, _ = _run([item], redact=lambda text: "" if text == "x" else text)
    assert [doc.text for doc in _docs(retrieval)] == ["terrain"]
    lone = concept("Plot", fr="x")
    report, retrieval, _, _ = _run([lone], redact=lambda text: "")
    assert report.documents == 0 and report.skipped == 1 and retrieval.indexed == []


def test_document_validation_error_at_build_is_skipped(monkeypatch):
    real = sync.Document

    def refusing(**kwargs):
        if kwargs["id"].startswith("class/Plot"):
            raise ValidationError.from_exception_data("Document", [])
        return real(**kwargs)

    monkeypatch.setattr(sync, "Document", refusing)
    report, retrieval, _, _ = _run([concept("Lot", fr="terrain"), concept("Plot", fr="parcelle")])
    assert report.status == "indexed" and report.skipped == 1 and report.documents == 1
    assert [doc.id for doc in _docs(retrieval)] == ["class/Lot@fr"]


def test_validation_error_at_index_is_index_unavailable():
    retrieval = FakeRetrieval()
    retrieval.index_error = ValidationError.from_exception_data("Document", [])
    report, _, state, _ = _run([concept("Lot")], retrieval=retrieval)
    assert report.status == "failed" and report.reason == "index_unavailable" and state.writes == []


def test_batches_of_64():
    concepts = [_individual(f"kind/k{i:03d}", {"fr": f"label {i}"}) for i in range(129)]
    report, retrieval, _, _ = _run(concepts)
    assert [len(batch) for batch in retrieval.indexed] == [64, 64, 1]
    assert report.documents == 129


def test_up_to_date_and_force():
    state = FakeStateStore(index_state(VERSION_A, ids=("class/Lot@fr",), concepts=1))
    report, retrieval, state, _ = _run([concept("Lot")], state=state)
    assert report.status == "up_to_date" and retrieval.indexed == [] and state.writes == []
    report, retrieval, state, _ = _run([concept("Lot")], state=state, force=True)
    assert report.status == "indexed" and len(retrieval.indexed) == 1 and len(state.writes) == 1


def test_no_ontology_writes_nothing():
    report, retrieval, state, _ = _run([], ontology=FakeOntology([(None, [], {})]))
    assert report.status == "no_ontology" and retrieval.indexed == [] and state.writes == []


def test_ontology_error_is_failed():
    ontology = FakeOntology([(version(), [], {})], error=StoreUnavailable())
    report, _, state, _ = _run([], ontology=ontology)
    assert report.status == "failed" and report.reason == "ontology_unavailable" and state.writes == []


def test_busy_when_lock_held():
    report, retrieval, state, ontology = _run([concept("Lot")], state=FakeStateStore(held=True))
    assert report.status == "busy" and retrieval.indexed == [] and state.writes == [] and not ontology.calls


def test_failure_leaves_state():
    previous = index_state(VERSION_B, ids=("old@fr",), concepts=1)
    state = FakeStateStore(previous)
    concepts = [_individual(f"kind/k{i:03d}", {"fr": f"label {i}"}) for i in range(70)]

    class Flaky(FakeRetrieval):
        def index(self, documents):
            if self.indexed:
                raise InferenceError("down")
            super().index(documents)

    report, retrieval, state, _ = _run(concepts, retrieval=Flaky(), state=state)
    assert report.status == "failed" and report.reason == "embedding_unavailable"
    assert state.state is previous and state.writes == [] and retrieval.deleted == []


def test_index_error_and_state_error_reasons():
    retrieval = FakeRetrieval()
    retrieval.index_error = StoreError("index", "Fake")
    report, _, state, _ = _run([concept("Lot")], retrieval=retrieval)
    assert report.reason == "index_unavailable" and state.writes == []
    broken = FakeStateStore()
    broken.unavailable = True
    report, _, _, _ = _run([concept("Lot")], state=broken)
    assert report.status == "failed" and report.reason == "state_unavailable"


def test_version_change_during_sync():
    ontology = FakeOntology([(version(VERSION_A), [concept("Lot")], {}), (version(VERSION_B), [], {})],
                            switch_after={3: 1})
    report, retrieval, state, _ = _run([], ontology=ontology)
    assert ontology.count("version") == 2
    assert report.status == "failed" and report.reason == "ontology_changed" and state.writes == []


def test_stale_ids_deleted():
    state = FakeStateStore(index_state(VERSION_B, ids=("class/Lot@fr", "class/Gone@fr", "kind/old@fr"), concepts=3))
    report, retrieval, state, _ = _run([concept("Lot")], state=state)
    assert retrieval.deleted == [(CONCEPT_COLLECTION, ["class/Gone@fr", "kind/old@fr"])]
    assert report.deleted == 2 and state.state.document_ids == ("class/Lot@fr",)


def test_state_written_last():
    order: list[str] = []
    state = FakeStateStore(index_state(VERSION_B, ids=("old@fr",), concepts=1))
    original = state.write
    state.write = lambda item: (order.append("write"), original(item))[1]
    retrieval = FakeRetrieval()
    retrieval.index = lambda docs: order.append("index")
    retrieval.delete_documents = lambda c, ids: order.append("delete") or len(ids)
    _run([concept("Lot")], retrieval=retrieval, state=state)
    assert order == ["index", "delete", "write"]


def test_logs_hold_no_label(caplog):
    label = "zzsecretlabel"
    with caplog.at_level(logging.DEBUG):
        _run([concept("Lot", fr=label)])
        _run([concept("Lot", fr=label)], redact=failing_redact)
    assert caplog.records and label not in caplog.text
