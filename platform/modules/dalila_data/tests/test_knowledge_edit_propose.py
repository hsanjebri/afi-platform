"""A person's edit is stored with who and when, listed newest first, and never touches the original row."""
from modules.dalila_data import contract
from modules.dalila_data.tests.knowledge_edit_helpers import ACTOR, ENTRY, LATER, NOW, trail  # noqa: F401


def test_propose_returns_the_stored_edit(trail):
    edit = contract.propose_knowledge_edit(ENTRY, "  Surface minimale ?  ", "500 m2.", ["surface", "min"],
                                           by=f" {ACTOR} ", now=NOW)
    assert (edit.entry_id, edit.question, edit.answer, edit.keywords) == (ENTRY, "Surface minimale ?", "500 m2.",
                                                                            ["surface", "min"])
    assert (edit.by, edit.at, edit.undone) == (ACTOR, NOW, False)
    assert contract.list_knowledge_edits() == [edit]


def test_list_is_newest_first_and_filters_by_entry(trail):
    first = contract.propose_knowledge_edit("1", "q1", "a1", [], by=ACTOR, now=NOW)
    second = contract.propose_knowledge_edit("3", "q3", "a3", [], by=ACTOR, now=NOW)
    third = contract.propose_knowledge_edit("1", "q1b", "a1b", [], by=ACTOR, now=LATER)
    assert [e.edit_id for e in contract.list_knowledge_edits()] == [third.edit_id, second.edit_id, first.edit_id]
    assert [e.edit_id for e in contract.list_knowledge_edits("1")] == [third.edit_id, first.edit_id]
    assert contract.list_knowledge_edits("2") == []


def test_list_limit_is_clamped(trail):
    for i in range(3):
        contract.propose_knowledge_edit("1", f"q{i}", "a", [], by=ACTOR, now=NOW)
    assert len(contract.list_knowledge_edits(limit=0)) == 1       # below 1 -> 1
    assert len(contract.list_knowledge_edits(limit=2)) == 2
    assert len(contract.list_knowledge_edits(limit=10_000)) == 3  # above the ceiling -> the ceiling, then what exists


def test_unknown_entry_is_refused_and_nothing_is_stored(trail):
    for bad in ("999", "abc", "", "1.0", "-1"):
        try:
            contract.propose_knowledge_edit(bad, "q", "a", [], by=ACTOR, now=NOW)
        except contract.KnowledgeEditRefused as refused:
            assert refused.reason == "unknown_entry", bad
        else:
            raise AssertionError(bad)
    assert contract.list_knowledge_edits() == []
