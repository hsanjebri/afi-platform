"""The Monday brief job: Monday 07:30 Tunis, after the 07:00 alerts; one pending draft per week and data; nothing
is sent. The contracts the brief reads are replaced by invented figures; no real data is read."""
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.worker import celery, weekly_brief
from modules.audit import service as audit_service
from modules.inference.tests.netaudit import NetworkAudit
from modules.insights import contract as insights
from modules.proc_contracts import contract as contracts
from modules.proc_drafts import service as drafts_service
from modules.proc_drafts import synthesis
from modules.proc_drafts.contract import DraftRejected, list_drafts

TASK = "proc_drafts.weekly_brief"


@pytest.fixture(autouse=True)
def stores():
    drafts_service._reset_memory_store()
    audit_service._reset_memory_store()
    yield
    drafts_service._reset_memory_store()
    audit_service._reset_memory_store()


@pytest.fixture
def figures(monkeypatch):
    """The brief's sources, replaced one at a time; `state` lets a test change the figures between runs."""
    state = {"alerts_total": 3}
    base = {"critical_total": 1, "critical": [], "uncomputed_total": 0, "uncomputed": [], "alerts_urgent": 0}
    # a fixed Monday morning: the week of the brief follows the run instant, whatever day the suite runs
    monkeypatch.setattr(drafts_service, "_now", lambda now=None: datetime(2026, 11, 23, 6, 30, tzinfo=UTC))
    monkeypatch.setattr(synthesis, "build_fields", lambda as_of: {**base, "alerts_total": state["alerts_total"]})
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: [
        contracts.TenderLot(id="1", n=1, status="opened", j120=datetime(2026, 11, 26, 9, 0))])
    monkeypatch.setattr(insights, "rassed_phase_two", lambda filters, include_risk, as_of=None: SimpleNamespace(
        committee_load=None, committee_load_status="unavailable",
        penalties=SimpleNamespace(contracts=6, late_contracts=4, capped_contracts=1, not_computable=0),
        budget=SimpleNamespace(committed_total="100", paid_total="40", undated=0)))
    return state


def test_beat_runs_the_brief_on_monday_0730():
    entry = celery.conf.beat_schedule["rassed-weekly-brief"]
    assert entry["task"] == TASK and TASK in celery.tasks
    schedule = entry["schedule"]
    assert schedule.day_of_week == {1} and schedule.hour == {7} and schedule.minute == {30}
    assert celery.conf.timezone == "Africa/Tunis"


def test_brief_runs_after_daily_alerts():
    alerts = celery.conf.beat_schedule["rassed-daily-alerts"]["schedule"]
    brief = celery.conf.beat_schedule["rassed-weekly-brief"]["schedule"]
    assert (min(alerts.hour), min(alerts.minute)) == (7, 0)
    assert (min(brief.hour), min(brief.minute)) > (min(alerts.hour), min(alerts.minute))


def test_task_name_appears_once_in_beat():
    tasks = [entry["task"] for entry in celery.conf.beat_schedule.values()]
    assert tasks.count(TASK) == 1


def test_job_creates_a_pending_draft(figures):
    result = weekly_brief.run()
    assert result["status"] == "created" and result["target"].startswith("weekly:2026-11-23:")
    drafts = list_drafts(kind="weekly_brief")
    assert [(d.id, d.status, d.label) for d in drafts] == [(result["draft_id"], "pending", "projet à valider")]
    assert drafts[0].fields["expiring_total"] == 1 and drafts[0].fields["penalty_late_contracts"] == 4


def test_job_twice_same_day_one_draft(figures):
    first, second = weekly_brief.run(), weekly_brief.run()
    assert first["draft_id"] == second["draft_id"]
    assert len(list_drafts(kind="weekly_brief")) == 1


def test_job_with_changed_figures_adds_a_draft(figures):
    weekly_brief.run()
    figures["alerts_total"] = 4
    weekly_brief.run()
    assert len(list_drafts(kind="weekly_brief")) == 2


def test_unavailable_data_returns_status_not_exception(figures, monkeypatch):
    def down(*a, **k):
        raise RuntimeError("tenders down")
    monkeypatch.setattr(contracts, "list_tenders", down)
    assert weekly_brief.run() == {"status": "unavailable"}
    assert list_drafts(kind="weekly_brief") == []


def test_rejected_synthesis_returns_status(figures, monkeypatch):
    def refuse(as_of):
        raise DraftRejected(synthesis.UNAVAILABLE)
    monkeypatch.setattr(synthesis, "build_fields", refuse)
    assert weekly_brief.run() == {"status": "unavailable"}


def test_job_sends_nothing(figures, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("the brief must not send or notify anything")
    monkeypatch.setattr(contracts, "notify_alerts", refuse)
    from modules.proc_contracts import service as contracts_service
    monkeypatch.setattr(contracts_service, "notify_alerts", refuse, raising=False)
    with NetworkAudit() as audit:
        assert weekly_brief.run()["status"] == "created"
    assert audit.events == []                       # no Telegram, no mail, no web call
