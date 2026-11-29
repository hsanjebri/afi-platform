"""The overlay in `list_knowledge_redacted`: an edit replaces the text, an undo restores it, others are untouched."""
from modules.dalila_data import contract, service
from modules.dalila_data.knowledge_edit_store import store
from modules.dalila_data.tests.knowledge_edit_helpers import ACTOR, LATER, NOW, source_rows, trail  # noqa: F401
from modules.dalila_data.tests.knowledge_helpers import FakeRedactor, digest, review


class Rows:
    """Stands for the knowledge SQL adapter."""

    def rows(self):
        return source_rows()

    def known_names(self):
        return []

    def last_import_run_id(self):
        return "run-1"


def export(reviewed):
    return service.list_knowledge_redacted(adapter=Rows(), review=reviewed, redact=FakeRedactor(),
                                           edits=store())


def reviewed_all():
    rows = source_rows()
    return review((1, digest(rows[0])), (3, digest(rows[2])))


def test_edit_then_export_returns_the_new_text_and_undo_restores_the_old(trail):
    before = {e.id: e for e in export(reviewed_all()).entries}
    edit = contract.propose_knowledge_edit("1", "Nouvelle question ?", "Nouvelle réponse.", ["a", "b"],
                                           by=ACTOR, now=NOW)
    after = {e.id: e for e in export(reviewed_all()).entries}
    assert (after[1].question, after[1].answer, after[1].keywords) == ("Nouvelle question ?", "Nouvelle réponse.", "a, b")
    assert after[1].content_sha256 != before[1].content_sha256
    assert after[3] == before[3]                                 # other entries untouched
    contract.undo_knowledge_edit(edit.edit_id, by=ACTOR, now=LATER)
    assert {e.id: e for e in export(reviewed_all()).entries} == before


def test_undoing_the_latest_edit_restores_the_previous_edit(trail):
    first = contract.propose_knowledge_edit("1", "q-first", "a-first", [], by=ACTOR, now=NOW)
    second = contract.propose_knowledge_edit("1", "q-second", "a-second", [], by=ACTOR, now=LATER)
    assert export(reviewed_all()).entries[0].question == "q-second"
    contract.undo_knowledge_edit(second.edit_id, by=ACTOR, now=LATER)
    assert export(reviewed_all()).entries[0].question == "q-first"
    contract.undo_knowledge_edit(first.edit_id, by=ACTOR, now=LATER)
    assert export(reviewed_all()).entries[0].question == source_rows()[0].question


def test_with_an_empty_review_file_only_the_edited_entry_is_exported(trail):
    nothing = export(review(ruling=False))
    assert nothing.entries == [] and nothing.held == {"pending_review": 2, "inactive": 1}
    contract.propose_knowledge_edit("1", "q", "a", [], by=ACTOR, now=NOW)
    result = export(review(ruling=False))
    assert [e.id for e in result.entries] == [1]
    assert result.held == {"pending_review": 1, "inactive": 1}   # row 1 left the held count; row 3 stays held


def test_an_edit_never_resurrects_an_inactive_row(trail):
    contract.propose_knowledge_edit("2", "q", "a", [], by=ACTOR, now=NOW)
    result = export(reviewed_all())
    assert [e.id for e in result.entries] == [1, 3]
    assert result.held == {"inactive": 1}


def test_without_edits_the_export_is_what_it_was(trail):
    result = export(reviewed_all())
    assert [e.id for e in result.entries] == [1, 3] and result.held == {"inactive": 1}
    assert result.entries[0].question == source_rows()[0].question
