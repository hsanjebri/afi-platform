"""The daily purge of recorded calls is scheduled once and does not read the recording setting."""
from datetime import UTC, datetime, timedelta

import app.worker as worker
from kernel.config import InferenceSettings, Settings
from modules.inference.recording_store import MemoryRecordingStore, StoredRecording
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, write_registry


def test_beat_entry_registered_once():
    entries = [name for name, e in worker.celery.conf.beat_schedule.items() if e["task"] == "inference.purge_recordings"]
    assert entries == ["inference-recordings-purge"]
    assert "inference.purge_recordings" in worker.celery.tasks or worker.purge_recordings.name == "inference.purge_recordings"


def test_purge_task_calls_contract_without_settings_flag(tmp_path):
    path = write_registry(tmp_path, [fake_model("fake.a")],
                          [{"task": "proc.gen", "operation": "generate", "priority": "live", "model": "fake.a"}])
    store = MemoryRecordingStore()
    store.save(StoredRecording(trace_id="a" * 32, task="proc.gen", operation="generate", level="internal",
                               model="fake.a", request=[("user", "q", "internal")], reply="r",
                               recorded_at=datetime.now(UTC) - timedelta(days=40)))
    settings = Settings(_env_file=None, inference=InferenceSettings(
        _env_file=None, registry_file=path, allow_fake=True, meter="off", cache_enabled=False,
        recording_store="memory", recording_enabled=False))
    rt = build_runtime(settings, recording_store=store)
    try:
        with use_runtime(rt):
            assert worker.purge_recordings() == {"deleted": 1}
    finally:
        shutdown(rt, timeout_s=0.5)
    assert store.list() == []
