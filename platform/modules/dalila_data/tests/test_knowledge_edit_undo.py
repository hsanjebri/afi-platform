"""Undo marks the edit, restores the previous text, and refuses a second undo or an unknown id."""
import pytest

from modules.dalila_data import contract
from modules.dalila_data.tests.knowledge_edit_helpers import ACTOR, LATER, NOW, trail  # noqa: F401


def test_undo_marks_the_edit_with_who_and_when(trail):
    edit = contract.propose_knowledge_edit("1", "q", "a", [], by=ACTOR, now=NOW)
    done = contract.undo_knowledge_edit(edit.edit_id, by=" boss ", now=LATER)
    assert (done.undone, done.undone_by, done.undone_at) == (True, "boss", LATER)
    assert contract.list_knowledge_edits()[0].undone is True


def test_double_undo_is_refused(trail):
    edit = contract.propose_knowledge_edit("1", "q", "a", [], by=ACTOR, now=NOW)
    contract.undo_knowledge_edit(edit.edit_id, by=ACTOR, now=LATER)
    with pytest.raises(contract.KnowledgeEditRefused) as refused:
        contract.undo_knowledge_edit(edit.edit_id, by=ACTOR, now=LATER)
    assert refused.value.reason == "already_undone"


def test_unknown_edit_is_refused(trail):
    for bad in ("nope", "", "0" * 32):
        with pytest.raises(contract.KnowledgeEditRefused) as refused:
            contract.undo_knowledge_edit(bad, by=ACTOR, now=NOW)
        assert refused.value.reason == "unknown_edit"


def test_undo_actor_bounds(trail):
    edit = contract.propose_knowledge_edit("1", "q", "a", [], by=ACTOR, now=NOW)
    for bad in ("", "a" * 101):
        with pytest.raises(contract.KnowledgeEditRefused) as refused:
            contract.undo_knowledge_edit(edit.edit_id, by=bad, now=LATER)
        assert refused.value.reason == "invalid_actor"
    assert contract.undo_knowledge_edit(edit.edit_id, by="a" * 100, now=LATER).undone is True
