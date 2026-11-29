"""The Dalila Monday brief job: Monday 07:45 Tunis, after the 02:30 summaries; one pending draft per week and data;
nothing is sent. The summary read is replaced one level below `breakdowns`, so the 5-session threshold really runs."""
from datetime import date
from types import SimpleNamespace

import pytest

from app.worker import celery, dalila_weekly_brief, weekly_brief
from modules.audit import service as audit_service
from modules.inference.tests.netaudit import NetworkAudit
from modules.insights import dashboard_dalila, service
from modules.insights.contract import BreakdownRow
from modules.proc_drafts import service as drafts_service
from modules.proc_drafts.contract import list_drafts

TASK = "proc_drafts.dalila_weekly_brief"
KIND = "dalila_weekly_brief"
TURN = "dalila_conversation.turn_completed"
WINDOW_DAY = date(2026, 11, 17)             # inside the window of AS_OF (Friday 2026-11-27): 2026-11-16..2026-11-22


@pytest.fixture(autouse=True)
def stores():
    drafts_service._reset_memory_store()
    audit_service._reset_memory_store()
    yield
    drafts_service._reset_memory_store()
    audit_service._reset_memory_store()


@pytest.fixture
def summary(monkeypatch):
    """Rows the nightly summary holds; a test appends to `rows`. The window asked is recorded in `calls`."""
    rows: list[BreakdownRow] = []
    calls: list[tuple[date, date]] = []

    def read_summary(engine, day_from, day_to, event_name):
        calls.append((day_from, day_to))
        return [r for r in rows if day_from <= r.day <= day_to and (event_name is None or r.event_name == event_name)]

    monkeypatch.setattr(service.sql_store, "read_summary", read_summary)
    monkeypatch.setattr(service, "get_engine", lambda: None)
    group = SimpleNamespace(key=1, zone_name_fr="Zone du port", lot_count=4, area_sum=20000, area_missing=0)
    marker = SimpleNamespace(code=1, name_fr="Zone du port", name_ar=None)
    monkeypatch.setattr(dashboard_dalila.tools, "group_lots", lambda **kw: SimpleNamespace(groups=[group]))
    monkeypatch.setattr(dashboard_dalila.tools, "zone_markers", lambda: SimpleNamespace(zones=[marker]))
    return SimpleNamespace(rows=rows, calls=calls)


def row(dimension, value, events=10, sessions=5):
    return BreakdownRow(day=WINDOW_DAY, event_name=TURN, dimension=dimension, value=value, n_events=events,
                        n_sessions=sessions)


def test_beat_runs_the_brief_on_monday_0745_tunis():
    entry = celery.conf.beat_schedule["dalila-weekly-brief"]
    assert entry["task"] == TASK and TASK in celery.tasks
    schedule = entry["schedule"]
    assert schedule.day_of_week == {1} and schedule.hour == {7} and schedule.minute == {45}
    assert celery.conf.timezone == "Africa/Tunis"


def test_brief_runs_after_the_nightly_summaries_and_offset_from_the_rassed_brief():
    summaries = celery.conf.beat_schedule["insights-nightly-summaries"]["schedule"]
    rassed = celery.conf.beat_schedule["rassed-weekly-brief"]["schedule"]
    ours = celery.conf.beat_schedule["dalila-weekly-brief"]["schedule"]
    assert (min(ours.hour), min(ours.minute)) > (min(summaries.hour), min(summaries.minute))
    assert (min(ours.hour), min(ours.minute)) != (min(rassed.hour), min(rassed.minute))
    assert [e["task"] for e in celery.conf.beat_schedule.values()].count(TASK) == 1


def test_the_rassed_brief_task_is_untouched():
    assert celery.conf.beat_schedule["rassed-weekly-brief"]["task"] == weekly_brief.name == "proc_drafts.weekly_brief"


def test_job_creates_a_pending_draft_from_released_cells(summary):
    summary.rows += [row("step", "governorate", 30, 10), row("step", "zone", 20, 8), row("step", "area", 9, 4),
                     row("language", "fr", 40, 9)]
    result = dalila_weekly_brief.run()
    assert result["status"] == "created" and result["target"].startswith("dalila_weekly:2026-11-23:")
    (draft,) = list_drafts(kind=KIND)
    assert (draft.id, draft.status, draft.label) == (result["draft_id"], "pending", "projet à valider")
    assert [(c["step"], c["n_sessions"], c["continuation"]) for c in draft.fields["journey"]] == [
        ("governorate", 10, None), ("zone", 8, 0.8)]          # area (4 sessions) is held back: absent, not 0
    assert draft.fields["no_data"] is False
    assert (date(2026, 11, 16), date(2026, 11, 22)) in summary.calls


def test_job_twice_gives_one_draft(summary):
    summary.rows.append(row("language", "fr", 40, 9))
    first, second = dalila_weekly_brief.run(), dalila_weekly_brief.run()
    assert first["draft_id"] == second["draft_id"] and len(list_drafts(kind=KIND)) == 1


def test_all_cells_withheld_still_gives_a_brief_saying_so(summary):
    summary.rows += [row("step", "governorate", 30, 4), row("language", "fr", 40, 4)]     # 4 sessions: all held
    result = dalila_weekly_brief.run()
    assert result["status"] == "created"
    (draft,) = list_drafts(kind=KIND)
    f = draft.fields
    assert f["no_data"] is True and f["journey"] == f["language"] == f["channel"] == f["demand_zones"] == []
    assert f["unanswered_days"] == [] and f["unmet_daily"] == []                        # no zeros either
    from modules.proc_drafts import documents
    text = documents.docx_text(documents.build_docx(draft))
    assert "Aucune donnée publiable" in text


def test_unavailable_data_returns_status_not_exception(summary, monkeypatch):
    def down(*a, **k):
        raise RuntimeError("summaries down")
    monkeypatch.setattr(service.sql_store, "read_summary", down)
    assert dalila_weekly_brief.run() == {"status": "unavailable"}
    assert list_drafts(kind=KIND) == []


def test_job_sends_nothing(summary):
    with NetworkAudit() as audit:
        assert dalila_weekly_brief.run()["status"] == "created"
    assert audit.events == []
