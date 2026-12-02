"""Capture of redacted text at call time (#20), through the real `CallProtection` path and the real SqlSink.

The test text carries sentinel values; none of them may be found in any table the trace path writes."""
import pytest
from sqlalchemy import text

from modules.inference.contract import GenerateRequest, KnownValues, PolicyBlocked, generate, stream
from modules.inference.tests.trace_helpers import (
    EMAIL,
    PERSON,
    PHONE,
    REFERENCE,
    SENTINELS,
    everything_stored,
    migrated,  # noqa: F401 - fixture
    payloads,
    traced_runtime,
)

pytestmark = pytest.mark.integration

BODY = f"Écrire à {EMAIL} ou appeler {PHONE} au sujet du dossier {REFERENCE} suivi par {PERSON}."


def gen(task="proc.only_luna", content=BODY, level="internal", known=None):
    return GenerateRequest(task=task, messages=[{"role": "user", "content": content, "level": level}], known=known)


def test_known_values_present_stores_no_text_and_no_sentinel(migrated, tmp_path):
    known = KnownValues(persons=[PERSON], references=[REFERENCE])
    with traced_runtime(tmp_path, migrated):
        generate(gen(content="Question sur le dossier en cours.", known=known))
    assert payloads(migrated) == [("ok", "lunaroute.chat", None, None, "known_values_present")]
    stored = everything_stored(migrated)
    assert not any(s in stored for s in SENTINELS) and "dossier en cours" not in stored


def test_text_holding_known_values_is_blocked_and_nothing_is_stored(migrated, tmp_path):
    known = KnownValues(persons=[PERSON], references=[REFERENCE])
    with traced_runtime(tmp_path, migrated):
        with pytest.raises(PolicyBlocked):
            generate(gen(known=known))
    assert payloads(migrated) == []
    assert not any(s in everything_stored(migrated) for s in SENTINELS)


def test_unknown_request_stores_the_redacted_wire_never_the_original(migrated, tmp_path):
    with traced_runtime(tmp_path, migrated) as (_, servers):
        generate(gen())
    (row,) = payloads(migrated)
    assert row[4] == "exported" and row[2]  # something was exported...
    assert EMAIL not in row[2] and PHONE not in row[2]  # ...and it is the redacted text, not the original
    assert row[3] == "ok-reply"
    sent = servers["lunaroute"].requests[0].json["messages"][0]["content"]
    assert row[2] == sent  # exactly what left AFI, nothing else


def test_reply_that_repeats_a_sentinel_is_withheld(migrated, tmp_path):
    with traced_runtime(tmp_path, migrated, {"*": f"reply:Contactez {EMAIL}"}):
        generate(gen(content="Question simple sur le délai."))
    (row,) = payloads(migrated)
    assert row[4] == "output_withheld" and row[3] is None and row[2] == "Question simple sur le délai."
    assert EMAIL not in everything_stored(migrated)


def test_confidential_level_is_never_stored(migrated, tmp_path):
    with traced_runtime(tmp_path, migrated):
        generate(gen(task="proc.only_ollama", level="confidential"))
    assert payloads(migrated) == [("ok", "ollama.chat", None, None, "level_too_high")]
    assert "Écrire à" not in everything_stored(migrated)


def test_local_destination_at_internal_level_is_not_stored(migrated, tmp_path):
    with traced_runtime(tmp_path, migrated):
        generate(gen(task="proc.only_ollama"))
    assert payloads(migrated) == [("ok", "ollama.chat", None, None, "local_unredacted")]
    assert not any(s in everything_stored(migrated) for s in SENTINELS)


def test_calls_table_gains_no_text_column(migrated, tmp_path):
    with traced_runtime(tmp_path, migrated):
        generate(gen())
    with migrated.connect() as conn:
        cols = {r[0] for r in conn.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='inference' "
            "AND table_name='calls'"))}
    assert cols == {"id", "recorded_at", "trace_id", "task", "operation", "priority", "data_level", "provider",
                    "model", "outcome", "error_kind", "attempt", "input_tokens", "output_tokens", "latency_ms",
                    "cost_usd", "fallback_used"}


def test_blocked_call_has_a_row_and_no_payload(migrated, tmp_path):
    with traced_runtime(tmp_path, migrated):
        with pytest.raises(PolicyBlocked):
            generate(gen(level="confidential"))  # lunaroute is cleared to internal only
    assert payloads(migrated) == []
    with migrated.connect() as conn:
        assert conn.execute(text("SELECT outcome FROM inference.calls")).scalars().all() == ["blocked"]


def test_capture_is_off_unless_enabled(migrated, tmp_path):
    with traced_runtime(tmp_path, migrated, trace_enabled=False):
        generate(gen())
    assert payloads(migrated) == []
    with migrated.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM inference.calls")).scalar() == 1


def test_a_failing_payload_write_does_not_cost_the_call_row(migrated, tmp_path):
    with migrated.begin() as conn:
        conn.execute(text("DROP TABLE inference.trace_payloads"))
    with traced_runtime(tmp_path, migrated):
        result = generate(gen())
    assert result.text == "ok-reply"
    with migrated.connect() as conn:
        assert conn.execute(text("SELECT outcome FROM inference.calls")).scalars().all() == ["ok"]


def test_stream_stores_redacted_input_and_the_streamed_output(migrated, tmp_path):
    with traced_runtime(tmp_path, migrated):
        chunks = list(stream(gen(task="proc.stream_luna")))
    assert chunks[-1].done
    (row,) = payloads(migrated)
    assert row[4] == "exported" and row[3] == "hello world" and EMAIL not in row[2]
