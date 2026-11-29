"""The day's alert changes (#88): raised or moved today, latest row per alert, most severe first."""
from datetime import datetime, timedelta

from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import AlertHistoryEntry
from modules.proc_contracts.service import alerts_changed_on, list_stored_alerts, sync_alerts
from modules.proc_contracts.tests.helpers import AS_OF, lot


def day(k: int):
    return AS_OF + timedelta(days=k)


def j120_in(days: int, n: int = 1, status: str = "under_evaluation"):
    return lot(n, status, opening=days - 121, sent_for_evaluation=days - 110)


def only(repo):
    (alert,) = list_stored_alerts(repo=repo)
    return alert


def append(repo, alert_id, at, action, by=None):
    return repo.append_alert_history(alert_id, [AlertHistoryEntry(at=at, action=action, by=by)])


def test_raised_today_is_counted():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    (change,) = alerts_changed_on(day(0), repo)
    assert change.action == "raised" and change.alert.lot_id == "1"


def test_level_changed_today_is_counted():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(3), repo)                       # due today
    sync_alerts(day(4), repo)                       # overdue
    (change,) = alerts_changed_on(day(4), repo)
    assert change.action == "level_changed" and change.alert.level == "overdue"


def test_raised_yesterday_is_not_counted():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(-1), repo)
    assert alerts_changed_on(day(0), repo) == []


def test_seen_again_today_is_not_counted():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    append(repo, only(repo).id, datetime.combine(day(1), datetime.min.time()), "seen_again")
    assert alerts_changed_on(day(1), repo) == []


def test_unacknowledged_from_earlier_day_is_not_counted():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    assert only(repo).status == "new"
    assert alerts_changed_on(day(1), repo) == []


def test_human_row_today_is_not_counted():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    append(repo, only(repo).id, datetime.combine(day(1), datetime.min.time()), "acknowledged", by="Responsable")
    assert alerts_changed_on(day(1), repo) == []


def test_resolved_alert_is_not_counted():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    alert = only(repo)
    repo.alerts[alert.id] = alert.model_copy(update={"status": "resolved"})
    assert alerts_changed_on(day(0), repo) == []


def test_latest_row_wins_when_raised_then_level_changed_same_day():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    later = datetime.combine(day(0), datetime.min.time()) + timedelta(hours=6)
    append(repo, only(repo).id, later, "level_changed")
    (change,) = alerts_changed_on(day(0), repo)
    assert change.action == "level_changed" and change.at == later


def test_order_is_severity_then_due():
    repo = InMemoryRepository([
        j120_in(3, 1),                # reminder, due in 3 days
        j120_in(-1, 2),               # overdue, due yesterday
        j120_in(-2, 3),               # overdue, due two days ago (same severity, earlier due first)
        j120_in(0, 4),                # due today
    ])
    sync_alerts(day(0), repo)
    got = [(c.alert.level, c.alert.n) for c in alerts_changed_on(day(0), repo)]
    assert got == [("overdue", 3), ("overdue", 2), ("due", 4), ("reminder", 1)]
