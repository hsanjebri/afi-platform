"""save_alerts_with_history on the in-memory and JSON stores: returns the history rows it inserts."""
import pytest

from modules.proc_contracts.adapters.json_files import JsonRepository
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import AlertHistoryEntry, ReadOnlyStore, StoredAlert
from modules.proc_contracts.tests.helpers import AS_OF
from datetime import datetime, timezone

NOW = datetime(2026, 6, 1, 8, 0, tzinfo=timezone.utc)


def alert(key, id=None):
    return StoredAlert(
        id=id, alert_key=f"{key}:j120", lot_id=key, n=int(key), milestone="j120", level="reminder",
        due=AS_OF, days_left=5, rule_id="R1", kind="legal", rule_status="active", source="test",
        message="m", audience=["buyer"], status="new", first_raised_at=NOW, last_seen_at=NOW)


def entry(action="raised", note=None):
    return AlertHistoryEntry(at=NOW, action=action, note=note)


def test_new_alert_with_one_entry_returns_it_with_id_and_alert_id():
    repo = InMemoryRepository([])
    [(saved, rows)] = repo.save_alerts_with_history([(alert("1"), [entry()])])
    assert saved.id == 1
    assert [(r.id, r.alert_id, r.action) for r in rows] == [(1, 1, "raised")]
    assert repo.alert_history(1) == rows


def test_update_without_entry_returns_empty_list():
    repo = InMemoryRepository([])
    [(saved, _)] = repo.save_alerts_with_history([(alert("1"), [entry()])])
    [(again, rows)] = repo.save_alerts_with_history([(saved, [])])
    assert again.id == saved.id and rows == []
    assert len(repo.history) == 1


def test_two_alerts_two_entries_each_return_their_own_rows():
    repo = InMemoryRepository([])
    out = repo.save_alerts_with_history([
        (alert("1"), [entry("raised"), entry("level_changed")]),
        (alert("2"), [entry("raised"), entry("resolved")])])
    (a1, r1), (a2, r2) = out
    assert [r.alert_id for r in r1] == [a1.id] * 2 and [r.alert_id for r in r2] == [a2.id] * 2
    ids = [r.id for r in r1 + r2]
    assert ids == sorted(ids) and len(set(ids)) == 4


def test_save_alerts_still_returns_the_alerts():
    repo = InMemoryRepository([])
    saved = repo.save_alerts([(alert("1"), [entry()])])
    assert [type(a) for a in saved] == [StoredAlert] and saved[0].id == 1


def test_json_store_is_read_only():
    with pytest.raises(ReadOnlyStore):
        JsonRepository().save_alerts_with_history([(alert("1"), [entry()])])
