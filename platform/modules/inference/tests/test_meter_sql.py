"""The meter against PostgreSQL, in a registered temporary database reached through the guard."""
import pytest
from sqlalchemy import inspect, text

from kernel.db import db_available
from kernel.migrations import upgrade
from kernel.testing import guarded_engine, require_temporary, temporary_database
from modules.inference.meter import AsyncMeter, MeterRow, SqlSink, calls

pytestmark = pytest.mark.integration

COLUMNS = {
    "id", "recorded_at", "trace_id", "task", "operation", "priority", "data_level", "provider", "model",
    "outcome", "error_kind", "attempt", "input_tokens", "output_tokens", "latency_ms", "cost_usd",
    "fallback_used",
}


def row(**kw) -> MeterRow:
    base = dict(trace_id="b" * 32, task="proc.legal_qa", operation="generate", priority="live",
                data_level="internal", provider="fake", model="m1", outcome="ok")
    return MeterRow(**{**base, **kw})


@pytest.fixture
def migrated():
    if not db_available():
        pytest.skip("PostgreSQL not reachable")
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            upgrade(engine=engine)
            yield url, engine
        finally:
            engine.dispose()


def test_rows_round_trip_and_totals(migrated):
    _, engine = migrated
    sink = SqlSink(engine)
    meter = AsyncMeter(sink, flush_interval_s=0.05)
    try:
        meter.record(row(input_tokens=10, output_tokens=5, cost_usd=0.000525, latency_ms=100))
        meter.record(row(outcome="failed", error_kind="timeout", attempt=2, latency_ms=300))
        meter.record(row(model=None, provider=None, outcome="blocked"))
        meter.flush(5.0)
        assert meter.stats()["written"] == 3 and meter.stats()["lost"] == 0
    finally:
        meter.close(2.0)
    with engine.connect() as conn:
        stored = conn.execute(text(
            "SELECT outcome, error_kind, cost_usd, recorded_at FROM inference.calls ORDER BY id")).all()
    assert [r[0] for r in stored] == ["ok", "failed", "blocked"]
    assert stored[1][1] == "timeout" and float(stored[0][2]) == 0.000525 and stored[0][3] is not None
    totals = {(t.task, t.model): t for t in sink.totals()}
    t = totals[("proc.legal_qa", "m1")]
    assert (t.calls, t.failures, t.input_tokens, t.output_tokens, t.cost_usd, t.mean_latency_ms) == (
        2, 1, 10, 5, 0.000525, 200.0)
    assert totals[("proc.legal_qa", None)].failures == 0


def test_calls_table_columns_are_exactly_the_metered_fields(migrated):
    _, engine = migrated
    assert {c["name"] for c in inspect(engine).get_columns("calls", schema="inference")} == COLUMNS
    assert {c.name for c in calls.columns} == COLUMNS


def test_statement_timeout_is_applied(migrated):
    url, engine = migrated
    with engine.connect() as conn:
        require_temporary(conn)  # the sink below connects to this very database
    sink = SqlSink(statement_timeout_ms=1234, database_url=url)
    try:
        with sink.engine.connect() as conn:
            assert conn.execute(text("SHOW statement_timeout")).scalar_one() == "1234ms"
    finally:
        sink.engine.dispose()
