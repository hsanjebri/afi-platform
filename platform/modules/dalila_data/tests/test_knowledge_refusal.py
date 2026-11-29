"""R3, R4: a row guards cannot redact, or that is empty once redacted, is refused alone; the rest of the export goes on."""
import logging

from modules.dalila_data.knowledge import build_export
from modules.dalila_data.tests.knowledge_helpers import FAKE_PHONE, FakeRedactor, digest, real_redactor, review, row
from modules.guards.contract import MAX_TEXT_CHARS


def test_redactor_error_refuses_row_only():
    bad, good = row(id=1, answer="BOOM"), row(id=2)
    export = build_export([bad, good], known_names=[], review=review((1, digest(bad)), (2, digest(good))),
                          import_run_id="run", redact=FakeRedactor(fail_on="BOOM"))
    assert [e.id for e in export.entries] == [2]
    assert export.held == {"refused": 1}


def test_text_at_guards_limit_is_redacted_and_over_limit_refused():
    at_limit = row(id=1, answer="a" * MAX_TEXT_CHARS)
    over = row(id=2, answer="a" * (MAX_TEXT_CHARS + 1))
    redact = real_redactor()
    reviewed = review((1, "0" * 64), (2, "0" * 64))  # hashes differ on purpose: only the refusal is under test
    export = build_export([at_limit, over], known_names=[], review=reviewed, import_run_id="run", redact=redact)
    assert export.held == {"changed_since_review": 1, "refused": 1}  # the row at the limit got through redaction


def test_blank_after_redaction_refused():
    only_phone = row(answer=FAKE_PHONE)
    export = build_export([only_phone], known_names=[], review=review((1, digest(only_phone))),
                          import_run_id="run", redact=real_redactor())
    assert export.entries == [] and export.held == {"refused": 1}


def test_blank_question_refused():
    blank = row(question="  ")
    export = build_export([blank], known_names=[], review=review((1, digest(blank))), import_run_id="run",
                          redact=FakeRedactor())
    assert export.held == {"refused": 1}


def test_logs_hold_no_row_text(caplog):
    secret = f"Le numero {FAKE_PHONE} de M. Karim SENTINEL-TEXT"
    rows = [row(id=1, question=secret, answer="BOOM " + secret), row(id=2, answer=secret, active=False)]
    with caplog.at_level(logging.DEBUG, logger="afi.dalila_data"):
        build_export(rows, known_names=["Karim Ben Ali"], review=review(), import_run_id="run",
                     redact=FakeRedactor(fail_on="BOOM"))
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "knowledge rows classified" in logged  # the log line exists, so the absence below means something
    for banned in (FAKE_PHONE, "Karim", "SENTINEL-TEXT"):
        assert banned not in logged
