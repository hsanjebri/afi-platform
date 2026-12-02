"""Delivery of meter rows to Langfuse (#20): per-row tracking, 2xx only, bounded batch and look-back window."""
from datetime import timedelta

import pytest
import sqlalchemy as sa

from modules.inference import trace_export
from modules.inference.tests.fake_http_server import Hang
from modules.inference.tests.trace_export_helpers import (
    NOW,
    FakeLangfuse,
    add_call,
    delivered,
    enable,
    payload_ids,
)
from modules.inference.tests.trace_helpers import migrated  # noqa: F401 - fixture

pytestmark = pytest.mark.integration


def run(engine, lf, **kw):
    return trace_export.export_traces(now=NOW, transport=lf.transport(), engine=engine, **kw)


def test_a_lower_id_committed_after_a_higher_one_was_delivered_is_still_delivered(migrated, monkeypatch):
    enable(monkeypatch)
    late = migrated.connect()
    tx = late.begin()
    low = late.execute(sa.text(
        "INSERT INTO inference.calls (recorded_at, trace_id, task, operation, priority, data_level, outcome, "
        "attempt, input_tokens, output_tokens, latency_ms, cost_usd, fallback_used) VALUES (:at, :t, 'proc.late', "
        "'generate', 'live', 'internal', 'ok', 1, 0, 0, 0, 0, false) RETURNING id"),
        {"at": NOW, "t": "c" * 32}).scalar_one()
    high = add_call(migrated, task="proc.early")  # commits first, with a higher id
    assert high > low
    with FakeLangfuse() as lf:
        first = run(migrated, lf)
        assert first.exported == 1 and delivered(migrated) == {high}
        tx.commit()
        late.close()
        second = run(migrated, lf)
    assert second.exported == 1 and delivered(migrated) == {low, high}
    assert {g["name"] for g in lf.generations()} == {"proc.early", "proc.late"}


@pytest.mark.parametrize("status", [500, 502, 401, 302])
def test_a_non_2xx_answer_leaves_the_rows_undelivered(migrated, monkeypatch, status):
    enable(monkeypatch)
    cid = add_call(migrated, payload=("texte", "reponse", "exported"))
    with FakeLangfuse() as lf:
        lf.status = status
        report = run(migrated, lf)
    assert (report.exported, report.skipped) == (0, 1)
    assert delivered(migrated) == set() and payload_ids(migrated) == {cid}


def test_a_timeout_leaves_the_rows_undelivered(migrated, monkeypatch):
    enable(monkeypatch)
    add_call(migrated)
    with FakeLangfuse() as lf:
        lf.server._handler = lambda request: Hang()
        report = trace_export.export_traces(now=NOW, transport=lf.transport(timeout_s=0.3), engine=migrated)
    assert (report.exported, report.skipped) == (0, 1) and delivered(migrated) == set()


def test_only_rows_langfuse_accepted_are_recorded(migrated, monkeypatch):
    enable(monkeypatch)
    ok, bad = add_call(migrated, task="proc.ok"), add_call(migrated, task="proc.bad")
    with FakeLangfuse() as lf:
        lf.fail_event_ids = {trace_export._id("event-generation", bad)}
        report = run(migrated, lf)
    assert (report.exported, report.skipped) == (1, 1) and delivered(migrated) == {ok}


def test_delivered_rows_are_not_sent_twice_and_their_payload_is_purged(migrated, monkeypatch):
    enable(monkeypatch)
    cid = add_call(migrated, payload=("texte", "reponse", "exported"))
    with FakeLangfuse() as lf:
        assert run(migrated, lf).exported == 1
        assert payload_ids(migrated) == set()
        again = run(migrated, lf)
    assert again.exported == 0 and len(lf.generations()) == 1 and delivered(migrated) == {cid}


def test_empty_batch_still_reports_the_meter_counters(migrated, monkeypatch):
    enable(monkeypatch)
    monkeypatch.setattr(trace_export, "meter_counters", lambda: (3, 2))
    with FakeLangfuse() as lf:
        report = run(migrated, lf)
    assert (report.exported, report.dropped_rows, report.lost_rows) == (0, 3, 2)
    (event,) = lf.events
    assert event["body"]["name"] == "afi.meter.status"
    assert event["body"]["metadata"] == {"process": "worker", "dropped_rows": 3, "lost_rows": 2}


@pytest.mark.parametrize("size,second", [(3, 0), (4, 1)])
def test_batch_is_bounded_and_the_rest_goes_next_run(migrated, monkeypatch, size, second):
    enable(monkeypatch, batch_size=3)
    for _ in range(size):
        add_call(migrated)
    with FakeLangfuse() as lf:
        assert run(migrated, lf).exported == 3
        assert run(migrated, lf).exported == second
    assert len(delivered(migrated)) == size


def test_look_back_window_boundary(migrated, monkeypatch):
    enable(monkeypatch, lookback_hours=24)
    edge = add_call(migrated, recorded_at=NOW - timedelta(hours=24))
    add_call(migrated, recorded_at=NOW - timedelta(hours=24, seconds=1))
    with FakeLangfuse() as lf:
        report = run(migrated, lf)
    assert report.exported == 1 and delivered(migrated) == {edge}


def test_payload_older_than_the_ttl_is_purged_even_when_not_delivered(migrated, monkeypatch):
    enable(monkeypatch, payload_ttl_hours=24)
    old = add_call(migrated, payload=("t", "r", "exported"), created_at=NOW - timedelta(hours=24, seconds=1))
    kept = add_call(migrated, payload=("t", "r", "exported"), created_at=NOW - timedelta(hours=24))
    with FakeLangfuse() as lf:
        lf.status = 500
        run(migrated, lf)
    assert payload_ids(migrated) == {kept} and old not in payload_ids(migrated)
