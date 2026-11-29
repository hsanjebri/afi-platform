import logging

import pytest
from pydantic import BaseModel, ValidationError

from modules.dalila_semantic import contract, knowledge
from modules.dalila_semantic.contract import MAX_TEXT_CHARS, InputRefused
from modules.dalila_semantic.tests.fakes import (
    FAKE_EMAIL, FAKE_PHONE, FakeRetrieval, expanding_redact, failing_redact, hit, make_ports,
)
from modules.inference.contract import InferenceError
from modules.retrieval.contract import RetrievalError

SOURCES = contract.dalila_sources.COLLECTION


def _validation_error() -> ValidationError:
    class _M(BaseModel):
        x: int

    try:
        _M(x="not a number")  # type: ignore[arg-type]
    except ValidationError as exc:
        return exc
    raise AssertionError


def _run(question="quel terrain pour un port", *, k=5, retrieval=None, **kwargs):
    retrieval = retrieval or FakeRetrieval()
    result = knowledge.search_knowledge(question, k=k, ports=make_ports(retrieval=retrieval, **kwargs))
    return result, retrieval


def test_passages_keep_source_and_citation():
    item = hit("d1", collection=SOURCES, title="Titre", excerpt="Extrait", source="src-1")
    item = item.model_copy(update={"citation": {"url": "https://example.invalid/a"}})
    result, retrieval = _run(retrieval=FakeRetrieval({SOURCES: [item]}))
    assert result.status == "ok" and result.reasons == []
    passage = result.passages[0]
    assert (passage.collection, passage.document_id, passage.source) == (SOURCES, "d1", "src-1")
    assert (passage.title, passage.excerpt) == ("Titre", "Extrait")
    assert passage.citation == {"url": "https://example.invalid/a"}
    assert retrieval.searches[0][1] == SOURCES and retrieval.searches[0][4] == "confidential"


def test_passage_carries_level():
    public = hit("p", collection=SOURCES, level="public")
    secret = hit("c", collection=SOURCES, level="confidential")
    result, _ = _run(retrieval=FakeRetrieval({SOURCES: [public, secret]}))
    assert [(p.document_id, p.level) for p in result.passages] == [("p", "public"), ("c", "confidential")]


def test_k_boundaries():
    for good in (1, 10):
        _run(k=good)
    for bad in (0, 11):
        with pytest.raises(InputRefused) as info:
            _run(k=bad)
        assert info.value.reason == "k"


def test_text_length_boundary():
    _, retrieval = _run("a" * MAX_TEXT_CHARS)
    assert len(retrieval.searches[0][0]) == MAX_TEXT_CHARS
    with pytest.raises(InputRefused) as info:
        _run("a" * (MAX_TEXT_CHARS + 1))
    assert info.value.reason == "too_long"
    result, retrieval = _run("x" * MAX_TEXT_CHARS, redact=expanding_redact)
    assert len(retrieval.searches[0][0]) <= MAX_TEXT_CHARS
    assert result.reasons == ["text_truncated"]


def test_redacted_question_only():
    _, retrieval = _run(f"ecrire a {FAKE_EMAIL} ou appeler {FAKE_PHONE} pour un terrain")
    sent = retrieval.searches[0][0]
    assert FAKE_EMAIL not in sent and FAKE_PHONE not in sent and "terrain" in sent


def test_nul_and_lone_surrogate():
    for blank in ("\x00", "\ud800", " \x00 \t"):
        with pytest.raises(InputRefused) as info:
            _run(blank)
        assert info.value.reason == "blank"
    _, retrieval = _run("ter\x00rain \ud800plot")
    assert retrieval.searches[0][0] == "terrain plot"


def test_redaction_failure_makes_no_search():
    result, retrieval = _run(redact=failing_redact)
    assert result.status == "unavailable" and result.passages == []
    assert result.reasons == ["redaction_failed"]
    assert retrieval.searches == []


@pytest.mark.parametrize("error, reason", [
    (InferenceError("down"), "embedding_unavailable"),
    (RetrievalError("down"), "index_unavailable"),
    (_validation_error(), "query_refused"),
])
def test_provider_failures_degrade(error, reason):
    result, _ = _run(retrieval=FakeRetrieval(error=error))
    assert result.status == "unavailable" and result.passages == [] and result.reasons == [reason]


def test_embedding_unavailable():
    result, _ = _run(retrieval=FakeRetrieval(error=InferenceError("down")))
    assert result.reasons == ["embedding_unavailable"]


def test_index_unavailable():
    result, _ = _run(retrieval=FakeRetrieval(error=RetrievalError("down")))
    assert result.reasons == ["index_unavailable"]


def test_search_validation_error_degrades():
    result, _ = _run(retrieval=FakeRetrieval(error=_validation_error()))
    assert result.status == "unavailable" and result.reasons == ["query_refused"]


def test_empty():
    result, _ = _run(retrieval=FakeRetrieval({SOURCES: []}))
    assert result.status == "empty" and result.passages == [] and result.reasons == []


def test_round_robin_merge(monkeypatch):
    monkeypatch.setattr(contract, "KNOWLEDGE_COLLECTIONS", ("c1", "c2"))
    retrieval = FakeRetrieval({
        "c1": [hit(f"a{i}", collection="c1") for i in range(3)],
        "c2": [hit(f"b{i}", collection="c2") for i in range(1)],
    })
    result, _ = _run(k=3, retrieval=retrieval)
    assert [p.document_id for p in result.passages] == ["a0", "b0", "a1"]
    result, _ = _run(k=10, retrieval=retrieval)
    assert [p.document_id for p in result.passages] == ["a0", "b0", "a1", "a2"]


def test_searches_sources_then_dump_knowledge():
    assert contract.KNOWLEDGE_COLLECTIONS == ("dalila_sources", "dalila_knowledge")
    _, retrieval = _run()
    assert [search[1] for search in retrieval.searches] == ["dalila_sources", "dalila_knowledge"]
    assert [search[4] for search in retrieval.searches] == ["confidential", "confidential"]


def test_dump_knowledge_passage_is_returned_with_its_citation_and_level():
    own = hit("knowledge/1", collection="dalila_knowledge", level="confidential", source="dalila_data.chatbot_knowledge#1")
    own = own.model_copy(update={"citation": {"table": "chatbot_knowledge", "id": 1, "kind": "internal"}})
    web = hit("d1", collection=SOURCES, level="public")
    result, _ = _run(retrieval=FakeRetrieval({SOURCES: [web], "dalila_knowledge": [own]}))
    assert [(p.collection, p.level) for p in result.passages] == [(SOURCES, "public"),
                                                                  ("dalila_knowledge", "confidential")]
    assert result.passages[1].citation == {"table": "chatbot_knowledge", "id": 1, "kind": "internal"}


def test_logs_hold_no_text(caplog):
    caplog.set_level(logging.DEBUG)
    secret = "zzsecretword"
    item = hit("d1", collection=SOURCES, title="titlesecret", excerpt="excerptsecret")
    _run(f"{secret} {FAKE_EMAIL}", retrieval=FakeRetrieval({SOURCES: [item]}))
    _run(secret, retrieval=FakeRetrieval(error=InferenceError(secret)))
    _run(secret, redact=failing_redact)
    for text in (secret, FAKE_EMAIL, "titlesecret", "excerptsecret"):
        assert text not in caplog.text
