"""Notes and amendment links never touch the corpus: search, lookup and listing are unchanged."""
from datetime import date

from modules.proc_legal import service
from modules.proc_legal.contract import (
    add_amendment_link,
    add_internal_note,
    get_article,
    hash_note_text,
    list_texts,
    receive_internal_note,
    search,
)
from modules.proc_legal.tests.amendment_helpers import TEXT, corpus  # noqa: F401


def snapshot():
    return (list_texts(), get_article(TEXT, "1", version="v2"), search("fictif", k=10, all_versions=True))


def test_notes_and_links_leave_the_corpus_unchanged(corpus):
    before = snapshot()
    assert before[2], "the corpus is searchable before"
    add_internal_note("note-fictive-1", "Evaluation en quinze jours fictif", "legal.admin")
    receive_internal_note("note-fictive-1", date(2026, 1, 5), hash_note_text("evaluation fictive"), "legal.admin")
    add_amendment_link(TEXT, "v1", "v2", "amends", "legal.admin")
    assert snapshot() == before


def test_note_title_is_not_searchable(corpus):
    add_internal_note("note-fictive-1", "Titre unique zorglub", "legal.admin")
    assert search("zorglub", k=10, all_versions=True) == []


def test_corpus_health_does_not_count_notes(corpus):
    base = service.health().details
    add_internal_note("note-fictive-1", "Note", "legal.admin")
    assert service.health().details == base
