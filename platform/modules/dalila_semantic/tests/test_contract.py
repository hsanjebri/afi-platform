import typing
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from modules.dalila_semantic import contract, service
from modules.dalila_semantic.ports import IndexState, StateUnavailable
from modules.dalila_sources import contract as sources_contract


def _concept_kwargs():
    return dict(iri="i", kind="class", class_iri=None, class_name="Lot", label="terrain", labels={"fr": "terrain"},
                how="exact", probability=None, zone_code=None, tool_kind=None, service_category=None, amenity_ids=[])


def test_models_reject_extra_fields_and_are_frozen():
    cases = [
        (contract.MappedConcept, _concept_kwargs()),
        (contract.Suggestion, dict(iri="i", kind="class", class_iri=None, class_name="Lot", label="l", labels={})),
        (contract.ConceptMapping, dict(status="ok", version=None, matched=[], suggestions=[], reasons=[])),
        (contract.ZoneSelection, dict(version="v", features=[], zone_codes=[], truncated=False)),
        (contract.KnowledgePassage, dict(collection="c", document_id="d", source="s", title="t", excerpt="e",
                                         citation={}, level="public")),
        (contract.KnowledgeResult, dict(status="empty", passages=[], reasons=[])),
        (contract.KnowledgeSyncReport, dict(status="indexed", version=None, documents=0, deleted=0, held={},
                                            reason=None)),
        (contract.SyncReport, dict(status="indexed", version=None, concepts=0, documents=0, skipped=0, deleted=0,
                                   reason=None)),
    ]
    for model, kwargs in cases:
        instance = model(**kwargs)
        with pytest.raises(ValidationError):
            model(**kwargs, extra=1)
        field = next(iter(kwargs))
        with pytest.raises(ValidationError):
            setattr(instance, field, kwargs[field])


def test_reason_values_are_the_closed_set():
    assert set(typing.get_args(contract.Reason)) == {
        "ontology_unavailable", "ontology_not_loaded", "ontology_changed", "concept_index_stale",
        "index_unavailable", "embedding_unavailable", "redaction_failed", "query_refused", "text_truncated",
        "decision_unavailable", "decision_uncertain", "lookups_capped"}
    with pytest.raises(ValidationError):
        contract.ConceptMapping(status="ok", version=None, matched=[], suggestions=[], reasons=["nope"])


def test_constants():
    assert contract.NONE_OPTION == "aucun de ces concepts"
    assert contract.MIN_DECISION_PROBABILITY == 0.5
    assert (contract.SHORTLIST_HITS, contract.SHORTLIST_SIZE, contract.MAX_DECISION_ROUNDS) == (20, 8, 2)
    assert (contract.MAX_TEXT_CHARS, contract.MAX_LOOKUPS, contract.MAX_NGRAM_WORDS) == (2000, 64, 3)
    assert (contract.MAX_SUGGESTIONS, contract.MAX_FEATURES, contract.MAX_KNOWLEDGE_K) == (3, 8, 10)
    assert contract.DECIDE_TASK == "dalila.concept_decide" and contract.CONCEPT_COLLECTION == "dalila_concepts"


def test_contract_functions_delegate_to_service(monkeypatch):
    calls = []
    monkeypatch.setattr(service, "map_concepts", lambda text, variety=None: calls.append(("map", text, variety)))
    monkeypatch.setattr(service, "zones_for", lambda features: calls.append(("zones", features)))
    monkeypatch.setattr(service, "search_knowledge", lambda question, k=5: calls.append(("search", question, k)))
    monkeypatch.setattr(service, "sync_concepts", lambda force=False: calls.append(("sync", force)))
    monkeypatch.setattr(service, "sync_knowledge", lambda force=False: calls.append(("sync_knowledge", force)))
    monkeypatch.setattr(service, "health", lambda: calls.append(("health",)))
    contract.map_concepts("terrain", variety="fr")
    contract.zones_for(["a", "b"])
    contract.search_knowledge("q", k=7)
    contract.sync_concepts(force=True)
    contract.sync_knowledge(force=True)
    contract.health()
    assert calls == [("map", "terrain", "fr"), ("zones", ["a", "b"]), ("search", "q", 7), ("sync", True),
                     ("sync_knowledge", True), ("health",)]


def test_errors_carry_only_their_reason():
    err = contract.SemanticError("some_reason")
    assert str(err) == "some_reason" and err.reason == "some_reason"
    assert str(contract.InputRefused("blank")) == "blank"
    assert isinstance(contract.InputRefused("blank"), contract.SemanticError)
    assert isinstance(contract.SemanticUnavailable("ontology_changed"), contract.SemanticError)


def test_knowledge_collections_read_through_sources_contract():
    assert contract.KNOWLEDGE_COLLECTIONS == ("dalila_sources", "dalila_knowledge")
    assert contract.KNOWLEDGE_COLLECTIONS == (sources_contract.COLLECTION, contract.DUMP_KNOWLEDGE_COLLECTION)
    assert contract.KNOWLEDGE_DOCUMENT_PREFIX == "knowledge/"


class _Store:
    def __init__(self, state=None, error=None):
        self._state, self._error = state, error

    def read(self):
        if self._error:
            raise self._error
        return self._state


def test_health_degraded_when_state_unavailable():
    report = service.health(_Store(error=StateUnavailable()))
    assert report.status == "degraded" and report.db_schema == "dalila_semantic"
    assert report.details == {"error": "state_unavailable"}


def test_health_degraded_on_any_database_error():
    assert service.health(_Store(error=RuntimeError("boom"))).status == "degraded"


def test_health_ok_with_stored_state_and_empty():
    state = IndexState(version="a" * 64, document_ids=("d1", "d2"), concepts=1, documents=2,
                       synced_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    report = service.health(_Store(state=state))
    assert report.status == "ok" and report.details == {"indexed_version": "a" * 12, "documents": 2}
    assert service.health(_Store()).details == {"indexed_version": None, "documents": 0}
