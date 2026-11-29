"""The recordings table against PostgreSQL: one redacted row per call, retention, monotone level."""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import inspect, text

from kernel.db import db_available
from kernel.migrations import upgrade
from kernel.testing import guarded_engine, temporary_database
from modules.inference.contract import Recording
from modules.inference.recording_store import (
    MemoryRecordingStore,
    SqlRecordingStore,
    StoredRecording,
    recordings,
    retention_cutoff,
)

pytestmark = pytest.mark.integration

COLUMNS = {
    "id", "recorded_at", "trace_id", "task", "operation", "level", "model", "request", "options",
    "max_tokens", "temperature", "reply", "provider", "input_tokens", "output_tokens", "cost_usd",
    "latency_ms", "fallback_used",
}
SECRET = "SECRET-REPLY-TEXT-42"


def call(trace: str, **kw) -> StoredRecording:
    base = dict(
        trace_id=trace, task="proc.gen", operation="generate", level="internal", model="fake.a",
        request=[("user", "question", "public")], options=[], max_tokens=64, temperature=0.0,
        reply="answer", provider="fake", input_tokens=3, output_tokens=2, cost_usd=0.000004,
        latency_ms=12,
    )
    return StoredRecording(**{**base, **kw})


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


def test_recordings_table_columns_are_exact(migrated):
    _, engine = migrated
    assert {c["name"] for c in inspect(engine).get_columns("recordings", schema="inference")} == COLUMNS
    assert {c.name for c in recordings.columns} == COLUMNS
    indexes = {i["name"] for i in inspect(engine).get_indexes("recordings", schema="inference")}
    assert "ix_inference_recordings_task_model_recorded_at" in indexes


def test_one_row_per_recorded_call(migrated):
    _, engine = migrated
    store = SqlRecordingStore(engine)
    store.save(call("a" * 32))
    store.save(call("b" * 32))
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM inference.recordings")).scalar_one() == 2
    rows = store.list()
    assert len(rows) == 2 and rows[0].request[0].content == "question" and rows[0].reply == "answer"


def test_seq_is_monotonic_and_unique(migrated):
    _, engine = migrated
    store = SqlRecordingStore(engine)
    store.save(call("a" * 32))
    store.save(call("b" * 32))
    store.save(call("c" * 32))
    rows = sorted(store.list(), key=lambda r: r.seq)
    assert [r.seq for r in rows] == [1, 2, 3]
    assert len({r.seq for r in rows}) == 3 and [r.id for r in rows] == [1, 2, 3]


def test_retention_boundary_keeps_29d23h59m_and_purges_exactly_30d(migrated):
    _, engine = migrated
    store = SqlRecordingStore(engine)
    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    store.save(call("a" * 32, recorded_at=now - timedelta(days=29, hours=23, minutes=59)))
    store.save(call("b" * 32, recorded_at=now - timedelta(days=30)))
    assert store.purge(retention_cutoff(now)) == 1
    assert [r.trace_id for r in store.list()] == ["a" * 32]


def test_purge_returns_deleted_count(migrated):
    _, engine = migrated
    store = SqlRecordingStore(engine)
    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    for index in range(3):
        store.save(call(f"{index}" * 32, recorded_at=now - timedelta(days=31)))
    store.save(call("k" * 32, recorded_at=now))
    assert store.purge(retention_cutoff(now)) == 3
    assert store.purge(retention_cutoff(now)) == 0


def test_level_only_rises_on_conflict(migrated):
    _, engine = migrated
    store = SqlRecordingStore(engine)
    store.save(call("a" * 32, level="internal", reply="first"))
    store.save(call("a" * 32, level="confidential", reply=SECRET))
    (row,) = store.list()
    assert row.level == "confidential" and row.reply == "first"  # text columns are never rewritten
    store.save(call("a" * 32, level="internal"))
    (row,) = store.list()
    assert row.level == "confidential"


def test_memory_store_matches_the_sql_rules():
    store = MemoryRecordingStore()
    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    store.save(call("a" * 32, level="internal", recorded_at=now - timedelta(days=30)))
    store.save(call("b" * 32, level="internal", recorded_at=now - timedelta(days=29, hours=23, minutes=59)))
    store.save(call("b" * 32, level="confidential"))
    assert store.purge(retention_cutoff(now)) == 1
    (row,) = store.list()
    assert row.level == "confidential"
    store.save(call("b" * 32, level="internal"))
    assert store.list()[0].level == "confidential"


def test_recording_validation_error_hides_text():
    with pytest.raises(Exception) as caught:
        Recording(
            id=1, seq=1, recorded_at=datetime.now(UTC), trace_id="a" * 32, task="proc.gen",
            operation="generate", level="internal", model="fake.a",
            request=[{"role": "user", "content": SECRET, "level": "public"}], reply=SECRET,
            temperature=9.0, usage={"provider": "fake", "model": "fake.a", "latency_ms": 1, "trace_id": "a" * 32},
        )
    assert SECRET not in str(caught.value) and SECRET not in repr(caught.value)
