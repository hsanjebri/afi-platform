"""Scheduling of the Langfuse export (#20): off by default, a beat entry only when enabled, never fatal."""
import pytest

from app import worker
from kernel.config import TraceSettings


def trace(**kw) -> TraceSettings:
    return TraceSettings(_env_file=None, **kw)


def enabled() -> TraceSettings:
    return trace(enabled=True, host="http://langfuse-web:3000", public_key="pk-fake", secret_key="sk-fake")


def test_no_beat_entry_when_disabled():
    assert worker.trace_beat_schedule(trace()) == {}
    assert all(e["task"] != worker.TRACE_EXPORT_TASK for e in worker.celery.conf.beat_schedule.values())


def test_beat_entry_when_enabled():
    entry = worker.trace_beat_schedule(enabled())["inference-export-traces"]
    assert entry == {"task": "inference.export_traces", "schedule": 60.0}


def test_task_is_registered_with_bounded_time():
    task = worker.celery.tasks[worker.TRACE_EXPORT_TASK]
    assert task.soft_time_limit == 50 and task.time_limit == 60 and task.max_retries == 3
    assert not getattr(task, "autoretry_for", ())


def test_task_returns_the_report_as_counts(monkeypatch):
    from modules.inference import contract
    report = contract.ExportReport(exported=2, skipped=1, dropped_rows=0, lost_rows=0, statuses={"exported": 2})
    monkeypatch.setattr(contract, "export_traces", lambda: report)
    assert worker.export_traces() == report.model_dump(mode="json")


def test_task_swallows_a_langfuse_failure(monkeypatch, caplog):
    from modules.inference import contract

    def boom():
        raise ConnectionError("http://secret-host.invalid refused")

    monkeypatch.setattr(contract, "export_traces", boom)
    assert worker.export_traces() == {"status": "failed"}
    assert "secret-host" not in caplog.text


def test_the_api_does_not_run_the_export():
    from pathlib import Path
    assert "export_traces" not in (Path(worker.__file__).parent / "api.py").read_text()
