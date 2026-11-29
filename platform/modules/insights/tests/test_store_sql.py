"""insights on PostgreSQL: capture, rebuild, breakdown threshold, on a migrated temporary database."""
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from kernel import migrations
from kernel.config import get_settings
from kernel.db import db_available
from kernel.events import Event
from kernel.testing import guarded_engine, temporary_database
from modules.insights import service, store
from modules.insights.contract import InsightsUnavailable, capture_store
from modules.insights.projection import RESIDUAL_VALUE
from modules.insights.store import SqlCaptureStore

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

DAY = date(2026, 11, 20)
AT = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


def session(i: int, fp: str = "a" * 8) -> tuple[str, str]:
    return (f"{i:064x}", fp)


def step_event(sess: tuple[str, str] | None, step: str = "opening", at: datetime = AT, eid: str | None = None,
               **extra) -> Event:
    payload = {"lot_id": "LOT-1", "step": step, "on": "2026-11-20", "previous": None, "correction": False,
               "status_before": "published", "status_after": "published", "flags": [],
               "session_ref": sess[0] if sess else None, "session_key_fp": sess[1] if sess else None,
               "actor_kind": "user" if sess else "system"}
    payload.update(extra)
    kwargs = {"id": eid} if eid else {}
    return Event(name="proc_contracts.step_recorded", payload=payload, source="proc_contracts", at=at, **kwargs)


def capture_all(engine, events):
    s = SqlCaptureStore(engine)
    for e in events:
        service.capture(e, store=s)


def rows(engine, sql="SELECT * FROM insights.daily_summary ORDER BY 1, 2, 3, 4"):
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text(sql))]


def summary(engine, dimension="all", value=""):
    with engine.connect() as conn:
        return conn.execute(text(
            "SELECT n_events, n_sessions FROM insights.daily_summary WHERE dimension = :d AND value = :v"),
            {"d": dimension, "v": value}).first()


def released(engine):
    return {(r.dimension, r.value): r for r in service.breakdowns(DAY, DAY, engine=engine)}


def rebuild(engine):
    return service.rebuild_summaries(DAY, DAY, engine=engine)


def test_same_event_twice_is_stored_once(engine):
    s = SqlCaptureStore(engine)
    e = step_event(session(1), eid="evt-1")
    assert service.capture(e, store=s) == "stored"
    assert service.capture(e, store=s) == "duplicate"
    assert rows(engine, "SELECT event_id FROM insights.events") == [("evt-1",)]


def test_capture_uses_the_installed_store(engine):
    class Fake:
        def __init__(self):
            self.got = []

        def insert_event(self, captured):
            self.got.append(captured)
            return True

    outer, inner = Fake(), Fake()
    with capture_store(outer):
        with capture_store(inner):
            assert service.capture(step_event(session(1))) == "stored"
        assert service._installed is outer
    assert service._installed is None
    assert len(inner.got) == 1 and outer.got == []
    assert rows(engine, "SELECT 1 FROM insights.events") == []


def test_unknown_event_is_ignored(engine):
    other = Event(name="proc_contracts.something", payload={}, source="proc_contracts", at=AT)
    assert service.capture(other, store=SqlCaptureStore(engine)) == "ignored"


def test_marker_is_stored_nowhere(engine):
    m = "MARKER-ZX81-secret"
    step = step_event(session(1), note=m, recorded_by=m, lot_id=f"LOT {m}")
    step.payload["flags"] = [m, m]
    alert = Event(name="proc_contracts.alert_raised", source="proc_contracts", at=AT, payload={
        "id": 7, "lot_id": "LOT-1", "n": 3, "milestone": "j120", "level": "overdue", "change": "raised",
        "due": "2026-12-01", "days_left": 5, "kind": "internal", "rule_status": "active", "rule_id": "j120",
        "status": "new", "message": m, "source": m, "legal_reference": m, "audience": m,
        "session_ref": None, "session_key_fp": None, "actor_kind": "system"})
    capture_all(engine, [step, alert])
    assert len(rows(engine, "SELECT 1 FROM insights.events")) == 2
    rebuild(engine)
    assert rows(engine, "SELECT 1 FROM insights.daily_summary")
    for table in ("events", "daily_summary"):
        assert all(m not in r[0] for r in rows(engine, f"SELECT t::text FROM insights.{table} t"))


def test_breakdown_suppressed_at_four_sessions(engine):
    capture_all(engine, [step_event(session(i)) for i in range(4)])
    rebuild(engine)
    assert summary(engine) == (4, 4)
    assert released(engine) == {}


def test_breakdown_returned_at_five_sessions(engine):
    capture_all(engine, [step_event(session(i)) for i in range(5)])
    rebuild(engine)
    got = released(engine)
    assert got[("all", "")].n_sessions == 5
    assert got[("step", "opening")].n_sessions == 5


def test_total_released_while_subgroup_of_four_is_suppressed(engine):
    evs = [step_event(session(i), step="opening") for i in range(4)] + [step_event(session(4), step="evaluation_report")]
    capture_all(engine, evs)
    rebuild(engine)
    got = released(engine)
    assert got[("all", "")].n_sessions == 5
    assert ("step", "opening") not in got and ("step", "evaluation_report") not in got
    assert summary(engine, "step", "opening") == (4, 4)


def test_four_sessions_over_two_keys_stay_suppressed(engine):
    capture_all(engine, [step_event(session(i, "a" * 8)) for i in range(4)]
                + [step_event(session(100 + i, "b" * 8)) for i in range(4)])
    rebuild(engine)
    assert summary(engine) == (8, 4)
    assert released(engine) == {}


def test_five_sessions_under_one_key_released_beside_another_key(engine):
    capture_all(engine, [step_event(session(i, "a" * 8)) for i in range(5)]
                + [step_event(session(100 + i, "b" * 8)) for i in range(2)])
    rebuild(engine)
    assert released(engine)[("all", "")].n_sessions == 5


def test_null_sessions_never_count(engine):
    capture_all(engine, [step_event(session(i)) for i in range(4)] + [step_event(None) for _ in range(10)])
    rebuild(engine)
    assert summary(engine) == (14, 4)
    assert released(engine) == {}


def test_same_session_counted_once(engine):
    capture_all(engine, [step_event(session(1)) for _ in range(5)])
    rebuild(engine)
    assert summary(engine) == (5, 1)
    assert released(engine) == {}


def test_rebuild_twice_gives_the_same_table(engine):
    capture_all(engine, [step_event(session(i)) for i in range(6)] + [step_event(None, step="evaluation_report")])
    first = rebuild(engine)
    before = rows(engine)
    second = rebuild(engine)
    assert before and rows(engine) == before and first == second


def test_failed_rebuild_leaves_the_previous_table(engine, monkeypatch):
    capture_all(engine, [step_event(session(i)) for i in range(5)])
    rebuild(engine)
    before = rows(engine)

    def boom(*a, **k):
        raise SQLAlchemyError("boom")

    monkeypatch.setattr(store, "_insert_groups", boom)
    with pytest.raises(InsightsUnavailable):
        rebuild(engine)
    assert rows(engine) == before


def test_rebuild_touches_only_its_window(engine):
    capture_all(engine, [step_event(session(i)) for i in range(5)])
    capture_all(engine, [step_event(session(i), at=datetime(2026, 11, 22, 10, 0, tzinfo=UTC)) for i in range(5)])
    service.rebuild_summaries(date(2026, 11, 20), date(2026, 11, 22), engine=engine)
    other_day = rows(engine, "SELECT * FROM insights.daily_summary WHERE day = '2026-11-22' ORDER BY 1, 2, 3, 4")
    assert other_day
    rebuild(engine)  # window is the 20th only
    assert rows(engine, "SELECT * FROM insights.daily_summary WHERE day = '2026-11-22' ORDER BY 1, 2, 3, 4") == other_day


def test_tunis_day_boundary(engine):
    late = datetime(2026, 11, 20, 23, 30, tzinfo=UTC)  # 00:30 on the 21st in Tunis (UTC+1)
    capture_all(engine, [step_event(session(1), at=late)])
    service.rebuild_summaries(date(2026, 11, 20), date(2026, 11, 21), engine=engine)
    assert {r[0] for r in rows(engine)} == {date(2026, 11, 21)}


def test_window_bounds(engine):
    with pytest.raises(ValueError):
        service.rebuild_summaries(date(2026, 11, 21), date(2026, 11, 20), engine=engine)
    with pytest.raises(ValueError):
        service.rebuild_summaries(date(2026, 1, 1), date(2027, 1, 2), engine=engine)  # 367 days
    assert service.rebuild_summaries(date(2026, 1, 1), date(2026, 12, 31), engine=engine).groups == 0  # 365 days


def test_recent_window_ignores_as_of(engine, monkeypatch):
    monkeypatch.setenv("AS_OF", "2020-01-15")
    get_settings.cache_clear()
    try:
        a = service.rebuild_recent_summaries(now=datetime(2026, 11, 27, 10, 0, tzinfo=UTC), engine=engine)
        assert (a.day_from, a.day_to) == (date(2026, 11, 20), date(2026, 11, 26))
        b = service.rebuild_recent_summaries(now=datetime(2026, 11, 26, 23, 30, tzinfo=UTC), engine=engine)
        assert (b.day_from, b.day_to) == (date(2026, 11, 20), date(2026, 11, 26))
        c = service.rebuild_recent_summaries(engine=engine)
        with engine.connect() as conn:
            expected = conn.execute(text("SELECT (now() AT TIME ZONE 'Africa/Tunis')::date - 1")).scalar_one()
        assert c.day_to == expected and c.day_to != date(2020, 1, 14)
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_breakdowns_window_bounds(engine):
    with pytest.raises(ValueError):
        service.breakdowns(DAY, DAY - timedelta(days=1), engine=engine)
    with pytest.raises(ValueError):
        service.breakdowns(DAY, DAY + timedelta(days=service.MAX_WINDOW_DAYS), engine=engine)
    service.breakdowns(DAY, DAY, engine=engine)
    service.breakdowns(DAY, DAY + timedelta(days=service.MAX_WINDOW_DAYS - 1), engine=engine)


def test_residual_row_counts_sessions_without_value(engine):
    """Sessions whose event has no status_after land in the residual cell, counted in distinct sessions."""
    capture_all(engine, [step_event(session(i), status_after="published") for i in range(5)]
                + [step_event(session(10 + i), status_after=None) for i in range(3)]
                + [step_event(session(10 + i), status_after=None) for i in range(3)])   # same sessions again
    rebuild(engine)
    assert summary(engine, "status_after", "published") == (5, 5)
    assert summary(engine, "status_after", RESIDUAL_VALUE) == (6, 3)
    assert summary(engine, "step", RESIDUAL_VALUE) is None      # every event has a step: no residual


def test_session_in_two_cells_counted_in_both_and_leaves_no_residual(engine):
    capture_all(engine, [step_event(session(i), status_after="published") for i in range(5)]
                + [step_event(session(i), status_after="opened") for i in range(5)])
    rebuild(engine)
    assert summary(engine, "status_after", "published") == (5, 5)
    assert summary(engine, "status_after", "opened") == (5, 5)
    assert summary(engine, "status_after", RESIDUAL_VALUE) is None
    assert summary(engine) == (10, 5)       # the total counts each session once
