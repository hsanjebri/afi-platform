"""Retention: 30 days by default, to the minute, whatever the recording setting."""
from datetime import UTC, datetime, timedelta

import pytest

from kernel.config import InferenceSettings, Settings
from modules.inference.contract import purge_recordings, recordings
from modules.inference.recording_store import MemoryRecordingStore, StoredRecording
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, write_registry

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


def stored(trace: str, age: timedelta) -> StoredRecording:
    return StoredRecording(trace_id=trace * 32, task="proc.gen", operation="generate", level="internal",
                           model="fake.a", request=[("user", "q", "internal")], reply="r",
                           recorded_at=NOW - age)


@pytest.fixture
def make(tmp_path):
    made = []

    def build(**kw):
        path = write_registry(tmp_path, [fake_model("fake.a")],
                              [{"task": "proc.gen", "operation": "generate", "priority": "live", "model": "fake.a"}])
        store = MemoryRecordingStore()
        settings = Settings(_env_file=None, inference=InferenceSettings(
            _env_file=None, registry_file=path, allow_fake=True, meter="off", cache_enabled=False,
            recording_store="memory", **kw))
        rt = build_runtime(settings, recording_store=store)
        made.append(rt)
        return rt, store

    yield build
    for rt in made:
        shutdown(rt, timeout_s=0.5)


def test_retention_boundary_keeps_29d23h59m_and_purges_exactly_30d(make):
    rt, store = make()
    store.save(stored("a", timedelta(days=29, hours=23, minutes=59)))
    store.save(stored("b", timedelta(days=30)))
    store.save(stored("c", timedelta(days=30, minutes=1)))
    with use_runtime(rt):
        assert purge_recordings(NOW) == 2
        assert [r.trace_id[0] for r in recordings()] == ["a"]


def test_purge_runs_when_recording_disabled(make):
    rt, store = make(recording_enabled=False)
    store.save(stored("a", timedelta(days=45)))
    with use_runtime(rt):
        assert type(rt.recorder).__name__ == "DisabledRecorder"
        assert purge_recordings(NOW) == 1 and recordings() == []


def test_purge_uses_configured_retention_days(make):
    rt, store = make(recording_retention_days=7)
    store.save(stored("a", timedelta(days=6, hours=23)))
    store.save(stored("b", timedelta(days=7)))
    with use_runtime(rt):
        assert purge_recordings(NOW) == 1
        assert [r.trace_id[0] for r in recordings()] == ["a"]


def test_purge_returns_zero_when_nothing_is_old(make):
    rt, store = make()
    store.save(stored("a", timedelta(days=1)))
    with use_runtime(rt):
        assert purge_recordings(NOW) == 0
