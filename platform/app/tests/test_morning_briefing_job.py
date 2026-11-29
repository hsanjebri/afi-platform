"""The morning briefing job (#88): enqueued after the sync, safe on failure, no beat entry before 07:00 Tunis."""
from datetime import date
from types import SimpleNamespace

from app import worker
from modules.proc_assistant import morning_briefing as mb
from modules.proc_assistant.contract import MorningBriefingReport
from modules.proc_assistant.tests.morning_helpers import facts
from modules.proc_contracts import contract as contracts
from modules.voice import contract as voice

AS_OF = date(2026, 12, 1)


class FakeBriefing:
    def __init__(self, fail: bool = False):
        self.seen = []
        self.fail = fail

    def delay(self, as_of: str) -> None:
        if self.fail:
            raise RuntimeError("broker down")
        self.seen.append(as_of)


def fake_report():
    return SimpleNamespace(as_of=AS_OF, model_dump=lambda mode="json": {"as_of": AS_OF.isoformat()})


def test_daily_alerts_enqueues_briefing_with_sync_as_of(monkeypatch):
    briefing = FakeBriefing()
    monkeypatch.setattr(worker, "morning_briefing", briefing)
    monkeypatch.setattr(contracts, "sync_alerts", fake_report)
    monkeypatch.setattr(contracts, "notify_alerts", lambda as_of: fake_report())
    summary = worker.daily_alerts.run()
    assert briefing.seen == [AS_OF.isoformat()]
    assert summary["morning_briefing"] == "enqueued"


def test_enqueue_failure_does_not_fail_sync(monkeypatch):
    monkeypatch.setattr(worker, "morning_briefing", FakeBriefing(fail=True))
    monkeypatch.setattr(contracts, "sync_alerts", fake_report)
    monkeypatch.setattr(contracts, "notify_alerts", lambda as_of: fake_report())
    summary = worker.daily_alerts.run()
    assert summary["morning_briefing"] is None
    assert summary["as_of"] == AS_OF.isoformat() and summary["notifications"] is not None


def test_briefing_task_returns_report_without_text(monkeypatch):
    report = MorningBriefingReport(
        as_of=AS_OF, chars=500, est_seconds=34, truncated=False, audio="no_voice",
        delivery=contracts.BriefingDelivery(configured=False, kind="none"))
    monkeypatch.setattr("modules.proc_assistant.contract.run_morning_briefing", lambda as_of: report)
    result = worker.morning_briefing.run(AS_OF.isoformat())
    assert result["as_of"] == AS_OF.isoformat() and result["audio"] == "no_voice"
    assert "text" not in result and "audio_bytes" not in result


def test_tts_failure_does_not_fail_job(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("tts down")

    monkeypatch.setattr(mb, "gather_briefing_facts", lambda as_of=None, settings=None: facts())
    monkeypatch.setattr(voice, "synthesize", broken)
    monkeypatch.setattr(contracts, "send_briefing", lambda *a, **k: contracts.BriefingDelivery(
        configured=True, kind="text", sent=["director_general"]))
    result = worker.morning_briefing.run(AS_OF.isoformat())
    assert result["audio"] == "failed" and result["duration_ms"] is None


def test_no_beat_entry_runs_briefing_before_alerts():
    entries = [entry for entry in worker.celery.conf.beat_schedule.values()
               if entry["task"] == "proc_assistant.morning_briefing"]
    for entry in entries:
        assert min(entry["schedule"].hour) >= 7
    assert "proc_assistant.morning_briefing" in worker.celery.tasks
