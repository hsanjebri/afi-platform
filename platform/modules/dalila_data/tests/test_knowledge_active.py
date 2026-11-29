"""R1: only active rows are redacted and exported; an inactive row is held before any redaction."""
from modules.dalila_data.knowledge import build_export
from modules.dalila_data.tests.knowledge_helpers import FakeRedactor, digest, review, row


def test_inactive_row_is_held_and_never_redacted():
    inactive = row(id=2, active=False)
    redactor = FakeRedactor()
    export = build_export([inactive], known_names=[], review=review((2, digest(inactive))), import_run_id="run",
                          redact=redactor)
    assert export.entries == []
    assert export.held == {"inactive": 1}
    assert redactor.calls == []  # an inactive row's text never reaches the redactor


def test_active_reviewed_row_is_exported():
    active = row(id=2, active=True)
    redactor = FakeRedactor()
    export = build_export([active], known_names=[], review=review((2, digest(active))), import_run_id="run",
                          redact=redactor)
    assert [e.id for e in export.entries] == [2]
    assert export.held == {}
    assert len(redactor.calls) == 3  # question, answer, keywords
    entry = export.entries[0]
    assert entry.level == "confidential" and entry.reviewed_on.isoformat() == "2026-12-01"
