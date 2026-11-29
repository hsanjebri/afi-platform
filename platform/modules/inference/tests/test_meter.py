"""The meter: cost from code, totals, and a recording path that can neither block nor raise."""
import logging
import threading
import time

from modules.inference.meter import AsyncMeter, MemorySink, MeterRow, cost_usd


def row(**kw) -> MeterRow:
    base = dict(trace_id="a" * 32, task="proc.legal_qa", operation="generate", priority="live",
                data_level="internal", provider="fake", model="m1", outcome="ok")
    return MeterRow(**{**base, **kw})


def test_cost_is_computed_by_code():
    assert cost_usd(1_000_000, 0, 3.0, 15.0) == 3.0
    assert cost_usd(0, 2_000_000, 3.0, 15.0) == 30.0
    assert cost_usd(1234, 567, 0.15, 0.6) == 0.000525  # 0.0001851 + 0.0003402 = 0.0005253, 6 places
    assert cost_usd(1, 1, 0.0, 0.0) == 0.0
    assert cost_usd(1, 0, 0.5, 0.0) == 0.000001  # 0.0000005 rounds half up
    assert cost_usd(1, 0, 0.4, 0.0) == 0.0


def test_totals_group_by_task_and_model():
    sink = MemorySink()
    sink.write([
        row(model="m1", input_tokens=10, output_tokens=5, cost_usd=0.5, latency_ms=100),
        row(model="m1", input_tokens=20, output_tokens=5, cost_usd=0.25, latency_ms=300),
        row(model="m2", input_tokens=1, latency_ms=50),
        row(task="proc.other", model="m1", latency_ms=10),
    ])
    totals = {(t.task, t.model): t for t in sink.totals()}
    assert set(totals) == {("proc.legal_qa", "m1"), ("proc.legal_qa", "m2"), ("proc.other", "m1")}
    t = totals[("proc.legal_qa", "m1")]
    assert (t.calls, t.input_tokens, t.output_tokens, t.cost_usd, t.mean_latency_ms) == (2, 30, 10, 0.75, 200.0)


def test_failures_count_failed_no_model_and_interrupted():
    sink = MemorySink()
    sink.write([row(outcome=o) for o in ("ok", "cached", "blocked", "failed", "no_model", "interrupted")])
    (t,) = sink.totals()
    assert (t.calls, t.failures) == (6, 3)


class SleepingSink(MemorySink):
    def __init__(self):
        super().__init__()
        self.release = threading.Event()

    def write(self, rows):
        self.release.wait(5)


def test_record_never_blocks():
    sink = SleepingSink()
    meter = AsyncMeter(sink, flush_interval_s=0.01)
    try:
        start = time.monotonic()
        for _ in range(1000):
            meter.record(row())
        assert time.monotonic() - start < 0.2
    finally:
        sink.release.set()
        meter.close(1.0)


def test_full_queue_drops_and_counts(caplog):
    sink = MemorySink()
    meter = AsyncMeter(sink, queue_max=3, flush_interval_s=30.0)
    try:
        with caplog.at_level(logging.WARNING, logger="afi.inference"):
            for _ in range(5):
                meter.record(row())
        stats = meter.stats()
        assert (stats["queued"], stats["dropped"]) == (3, 2)
        assert any(r.levelno == logging.WARNING and "dropped" in r.getMessage() for r in caplog.records)
        meter.flush(2.0)
        assert len(sink.rows) == 3 and meter.stats()["written"] == 3
    finally:
        meter.close(1.0)


def test_full_queue_record_returns_at_once():
    sink = SleepingSink()
    meter = AsyncMeter(sink, queue_max=1, flush_interval_s=0.01)
    try:
        for _ in range(3):  # fill the queue; the writer is stuck in the sink
            meter.record(row())
        slowest = 0.0
        for _ in range(20):
            start = time.monotonic()
            meter.record(row())
            slowest = max(slowest, time.monotonic() - start)
        assert slowest < 0.1
        assert meter.stats()["dropped"] >= 15
    finally:
        sink.release.set()
        meter.close(1.0)


class FailingSink(MemorySink):
    def write(self, rows):
        raise RuntimeError("secret prompt text must not be logged")


def test_failing_sink_counts_lost_and_logs(caplog):
    meter = AsyncMeter(FailingSink(), flush_interval_s=30.0)
    try:
        with caplog.at_level(logging.WARNING, logger="afi.inference"):
            for _ in range(4):
                meter.record(row())
            meter.flush(2.0)
        assert meter.stats()["lost"] == 4 and meter.stats()["written"] == 0
        text = " ".join(r.getMessage() for r in caplog.records)
        assert "RuntimeError" in text and "4" in text
        assert "secret" not in text
        assert all(r.exc_info is None for r in caplog.records)
    finally:
        meter.close(1.0)


def test_close_stops_the_writer_thread():
    meter = AsyncMeter(MemorySink(), flush_interval_s=0.01)
    meter.record(row())
    writer = meter._thread
    assert writer is not None and writer.is_alive()
    meter.close(2.0)
    # this meter's own writer: other tests in the same process may leave their meters running
    assert not writer.is_alive()


def test_busy_preempted_kinds_recorded():
    from typing import get_args

    from modules.inference.adapters.base import ErrorKind
    assert {"busy", "preempted"} <= set(get_args(ErrorKind))  # the kinds the attempt rows are filled with
    sink = MemorySink()
    sink.write([row(outcome="failed", error_kind=k) for k in ("busy", "preempted")] + [row()])
    assert sorted(r.error_kind or "" for r in sink.rows) == ["", "busy", "preempted"]
    (t,) = sink.totals()
    assert (t.calls, t.failures) == (3, 2)
    assert max(len(k) for k in ("busy", "preempted")) <= 32  # the String(32) column
