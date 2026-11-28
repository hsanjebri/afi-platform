"""Stored alerts on PostgreSQL (#47, #66): migrated temporary database, synthetic lots only."""
from datetime import timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.proc_contracts.adapters.sql import SqlRepository
from modules.proc_contracts.contract import LifecycleEvent
from modules.proc_contracts.service import (
    acknowledge_alert, get_alert_history, list_stored_alerts, record_event, sync_alerts,
)
from modules.proc_contracts.tests.helpers import AS_OF, lot

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]


def day(k):
    return AS_OF + timedelta(days=k)


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


def lots():
    return [lot(1, "under_evaluation", opening=3 - 121, sent_for_evaluation=-100),
            lot(2, "approved_waiting_signature", opening=2 - 121, sent_for_evaluation=-110,
                evaluation_report=-60, commission_submission=-50, board_date=-30)]


def test_alert_persists_between_runs_on_postgres(engine):
    """#66 regression on the real store: a new process (new adapter) finds the alert and its status."""
    SqlRepository(engine).replace_all(lots(), [])
    first = sync_alerts(day(0), SqlRepository(engine))
    assert (first.raised, first.active) == (2, 2)
    a = list_stored_alerts(n=1, repo=SqlRepository(engine))[0]
    acknowledge_alert(a.id, "Responsable achats", "vu", SqlRepository(engine))

    again = sync_alerts(day(0), SqlRepository(engine))            # same day: nothing changes
    assert (again.raised, again.level_changed, again.resolved, again.published) == (0, 0, 0, 0)
    sync_alerts(day(1), SqlRepository(engine))                     # next run, next day
    stored = {x.n: x for x in list_stored_alerts(repo=SqlRepository(engine))}
    assert stored[1].id == a.id and stored[1].status == "acknowledged" and stored[1].days_left == 2
    assert [h.action for h in get_alert_history(a.id, SqlRepository(engine))] == ["raised", "acknowledged"]


def test_levels_resolution_and_history_on_postgres(engine):
    repo = SqlRepository(engine)
    repo.replace_all(lots(), [])
    for k in (0, 2, 3):                                            # lot 2: reminder, due, overdue
        sync_alerts(day(k), repo)
    record_event(LifecycleEvent(lot_id="2", step="signature_date", on=day(3), recorded_by="DG", confirmed=True),
                 day(3), repo)
    sync_alerts(day(3), repo)
    a2 = list_stored_alerts(n=2, repo=repo)[0]
    assert a2.status == "resolved" and a2.level == "overdue"
    history = get_alert_history(a2.id, repo)
    assert [h.action for h in history] == ["raised", "level_changed", "level_changed", "resolved"]
    assert history[-1].note == "Contrat signé : alerte close." and history[-1].by is None
    assert a2.audience and isinstance(a2.flags, list)


def test_unique_alert_key_is_enforced(engine):
    repo = SqlRepository(engine)
    repo.replace_all(lots(), [])
    sync_alerts(day(0), repo)
    a = repo.list_stored_alerts()[0]
    with pytest.raises(IntegrityError):
        repo.save_alerts([(a.model_copy(update={"id": None}), [])])
    assert len(repo.list_stored_alerts()) == 2                     # the failed transaction wrote nothing


def test_save_with_history_returns_inserted_ids(engine):
    from modules.proc_contracts.tests.test_save_with_history import alert, entry
    repo = SqlRepository(engine)
    out = repo.save_alerts_with_history([
        (alert("1"), [entry("raised")]),
        (alert("2"), [entry("raised"), entry("level_changed")]),
        (alert("3"), [])])
    (a1, r1), (a2, r2), (a3, r3) = out
    assert a1.id and a2.id and a3.id and r3 == []
    assert [r.alert_id for r in r1] == [a1.id] and [r.alert_id for r in r2] == [a2.id] * 2
    ids = [r.id for r in r1 + r2]
    assert ids == sorted(ids) and len(set(ids)) == 3
    assert [h.id for h in repo.alert_history(a1.id)] == [r.id for r in r1]
    assert [h.id for h in repo.alert_history(a2.id)] == [r.id for r in r2]
    again = repo.save_alerts_with_history([(a1, [])])                 # update without entry
    assert again[0][1] == []
    assert [a.id for a in repo.save_alerts([(alert("4"), [])])] != [None]


def test_notifications_append_history_only_on_postgres(engine):
    """#47: a send adds `notified` rows (16 characters at most) without rewriting the alert row."""
    from modules.proc_contracts import notify
    from modules.proc_contracts.adapters.fake_notifier import FakeNotifier
    repo = SqlRepository(engine)
    repo.replace_all(lots(), [])
    sync_alerts(day(0), repo)
    a = list_stored_alerts(n=1, repo=repo)[0]
    acknowledge_alert(a.id, "Responsable achats", None, repo)
    fake = FakeNotifier()
    report = notify.notify_alerts(day(0), SqlRepository(engine), fake, sleep=lambda s: None)
    assert report.sent == len(fake.sent) >= 2
    again = notify.notify_alerts(day(0), SqlRepository(engine), fake, sleep=lambda s: None)
    assert again.sent == 0                                          # same day: nothing twice
    assert list_stored_alerts(n=1, repo=SqlRepository(engine))[0].status == "acknowledged"
    assert [h.action for h in get_alert_history(a.id, SqlRepository(engine))] == ["raised", "acknowledged", "notified"]
