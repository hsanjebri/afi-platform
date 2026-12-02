"""Internal notes: awaiting until a person records the receipt; only a hash of the text is kept."""
from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from modules.proc_legal import service
from modules.proc_legal.contract import (
    InternalNote,
    NoteRefused,
    add_internal_note,
    get_internal_note,
    hash_note_text,
    list_internal_notes,
    receive_internal_note,
)

HASH = hash_note_text("Texte fictif d'une note interne (invente, etiquete comme tel).")


def test_a_new_note_is_awaiting_and_internal():
    note = add_internal_note("note-fictive-1", "Note fictive (invente)", "legal.admin")
    assert (note.status, note.label, note.received_on, note.text_hash) == ("awaiting", "internal", None, None)
    assert note.revision == 1 and note.recorded_at is not None


def test_receipt_makes_it_received_and_keeps_history():
    add_internal_note("note-fictive-1", "Note fictive (invente)", "legal.admin", text_ref="ref-fictive")
    received = receive_internal_note("note-fictive-1", date(2026, 11, 20), HASH, "legal.admin")
    assert (received.status, received.received_on, received.text_hash) == ("received", date(2026, 11, 20), HASH)
    assert received.text_ref == "ref-fictive" and received.revision == 2
    assert get_internal_note("note-fictive-1") == received


def test_receipt_day_boundary_against_the_tunis_today(monkeypatch):
    from datetime import UTC, datetime
    monkeypatch.setattr(service, "_now", lambda: datetime(2026, 11, 28, 10, 0, tzinfo=UTC))
    add_internal_note("note-fictive-1", "Note fictive (invente)", "legal.admin")
    with pytest.raises(NoteRefused) as exc:
        receive_internal_note("note-fictive-1", date(2026, 11, 28) + timedelta(days=1), HASH, "legal.admin")
    assert exc.value.reason == "received_in_future"
    assert receive_internal_note("note-fictive-1", date(2026, 11, 28), HASH, "legal.admin").status == "received"


def test_refusals_have_stable_codes():
    add_internal_note("note-fictive-1", "Note fictive (invente)", "legal.admin")
    with pytest.raises(NoteRefused) as exc:
        add_internal_note("note-fictive-1", "Autre", "legal.admin")
    assert exc.value.reason == "note_exists"
    with pytest.raises(NoteRefused) as exc:
        receive_internal_note("absente", date(2026, 1, 1), HASH, "legal.admin")
    assert exc.value.reason == "unknown_note"
    with pytest.raises(NoteRefused) as exc:
        receive_internal_note("note-fictive-1", date(2026, 1, 1), "", "legal.admin")
    assert exc.value.reason == "text_hash_required"


def test_no_text_field_exists_and_the_hash_must_be_a_digest():
    assert "text" not in InternalNote.model_fields
    with pytest.raises(ValidationError):
        InternalNote(note_id="n1", title="t", text_hash="pas-un-hash", recorded_by="legal.admin")
    with pytest.raises(ValidationError):
        InternalNote(note_id="n1", title="t", text="texte", recorded_by="legal.admin")


def test_hash_ignores_whitespace_only_changes():
    assert hash_note_text("a  b\n c") == hash_note_text("a b c") != hash_note_text("a b d")


def test_list_gives_the_newest_revision_of_each_note():
    add_internal_note("note-b", "B", "legal.admin")
    add_internal_note("note-a", "A", "legal.admin")
    receive_internal_note("note-a", date(2026, 1, 2), HASH, "legal.admin")
    assert [(n.note_id, n.status) for n in list_internal_notes()] == [("note-a", "received"), ("note-b", "awaiting")]
