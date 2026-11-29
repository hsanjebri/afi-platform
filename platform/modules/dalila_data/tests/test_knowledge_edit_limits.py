"""Bounds of every field, at 0, 1, the maximum and the maximum plus one."""
import pytest

from modules.dalila_data import contract
from modules.dalila_data.tests.knowledge_edit_helpers import ACTOR, NOW, trail  # noqa: F401


def propose(question="q", answer="a", keywords=(), by=ACTOR):
    return contract.propose_knowledge_edit("1", question, answer, list(keywords), by=by, now=NOW)


def reason(**kwargs) -> str:
    with pytest.raises(contract.KnowledgeEditRefused) as refused:
        propose(**kwargs)
    return refused.value.reason


def test_constants_are_the_planned_bounds():
    assert (contract.MAX_ACTOR_CHARS, contract.MAX_QUESTION_CHARS, contract.MAX_ANSWER_CHARS) == (100, 300, 4000)
    assert (contract.MAX_KEYWORDS, contract.MAX_KEYWORD_CHARS) == (20, 50)


@pytest.mark.parametrize(("field", "maximum"), [("question", 300), ("answer", 4000)])
def test_text_bounds(trail, field, maximum):
    assert reason(**{field: ""}) == "empty"
    assert reason(**{field: " \n\t "}) == "empty"          # blank after strip
    assert getattr(propose(**{field: "x"}), field) == "x"
    assert len(getattr(propose(**{field: "x" * maximum}), field)) == maximum
    assert reason(**{field: "x" * (maximum + 1)}) == "too_long"
    assert len(getattr(propose(**{field: " " + "x" * maximum + " "}), field)) == maximum  # strip happens first


def test_keyword_count_bounds(trail):
    assert propose(keywords=[]).keywords == []
    assert len(propose(keywords=["k"]).keywords) == 1
    assert len(propose(keywords=[f"k{i}" for i in range(20)]).keywords) == 20
    assert reason(keywords=[f"k{i}" for i in range(21)]) == "too_long"


def test_keyword_length_bounds(trail):
    assert reason(keywords=[""]) == "empty"
    assert reason(keywords=["   "]) == "empty"
    assert propose(keywords=["k"]).keywords == ["k"]
    assert len(propose(keywords=["k" * 50]).keywords[0]) == 50
    assert reason(keywords=["k" * 51]) == "too_long"


def test_actor_bounds(trail):
    assert reason(by="") == "invalid_actor"
    assert reason(by="   ") == "invalid_actor"
    assert propose(by="a").by == "a"
    assert len(propose(by="a" * 100).by) == 100
    assert reason(by="a" * 101) == "invalid_actor"
    assert reason(by="bad\x00actor") == "invalid_actor"
    assert reason(by=None) == "invalid_actor"  # type: ignore[arg-type]


def test_a_refusal_stores_nothing(trail):
    reason(question="")
    reason(answer="x" * 4001)
    assert contract.list_knowledge_edits() == []
