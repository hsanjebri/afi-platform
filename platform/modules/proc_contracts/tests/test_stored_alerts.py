"""Stored alerts (#47, #66) on the in-memory store, synthetic lots only (tests/helpers.py)."""
from datetime import UTC, datetime, timedelta

import pytest

from kernel.events import bus
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import AlertNotFound, AlertRejected, LifecycleEvent
from modules.proc_contracts.service import (
    acknowledge_alert, get_alert_history, list_stored_alerts, record_event, sync_alerts,
)
from modules.proc_contracts.tests.helpers import AS_OF, lot


def day(k: int):
    return AS_OF + timedelta(days=k)


def j120_in(days: int, n: int = 1, status: str = "under_evaluation", **steps):
    """A lot whose J120 falls `days` after AS_OF and no other milestone near it."""
    return lot(n, status, opening=days - 121, sent_for_evaluation=days - 110, **steps)


def actions(repo, alert_id):
    return [h.action for h in get_alert_history(alert_id, repo)]


def only(repo, **kw):
    (a,) = list_stored_alerts(repo=repo, **kw)
    return a


@pytest.fixture
def events():
    seen = []
    bus.subscribe("proc_contracts.alert_raised", seen.append)
    yield seen
    bus.unsubscribe("proc_contracts.alert_raised", seen.append)


# ---- #66 regression ------------------------------------------------------------------
def test_alert_persists_between_two_runs_with_its_status():
    """#66: before the fix nothing was stored, so a second run knew nothing of the first."""
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    first = only(repo)
    acknowledge_alert(first.id, "Responsable achats", "vu en réunion", repo)
    sync_alerts(day(1), repo)                       # next run, next day
    again = only(repo)
    assert again.id == first.id and again.status == "acknowledged"
    assert again.first_raised_at == first.first_raised_at and again.last_seen_at.date() == day(1)
    assert again.days_left == 2 and again.message.endswith("fin de validité des offres.")


# ---- idempotence -----------------------------------------------------------------------
def test_two_syncs_on_the_same_day_change_nothing(events):
    repo = InMemoryRepository([j120_in(3, 1), j120_in(-30, 2, "approved_waiting_signature", board_date=-60)])
    r1 = sync_alerts(day(0), repo)
    rows, history = repo.list_stored_alerts(), list(repo.history)
    r2 = sync_alerts(day(0), repo)
    assert repo.list_stored_alerts() == rows and repo.history == history
    assert (r1.raised, r1.published) == (2, 2)
    assert (r2.raised, r2.level_changed, r2.resolved, r2.published, r2.unchanged) == (0, 0, 0, 0, 2)
    assert len(events) == 2                          # nothing published on the second run


def test_alert_key_is_stable_and_unique():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    sync_alerts(day(3), repo)
    (a,) = repo.list_stored_alerts()
    assert a.alert_key == "1:j120"
    with pytest.raises(ValueError, match="duplicate"):
        repo.save_alerts([(a.model_copy(update={"id": None}), [])])


# ---- levels ------------------------------------------------------------------------------
def test_level_moves_reminder_due_overdue_escalation_with_history(events):
    repo = InMemoryRepository([j120_in(3)])
    for k, level in ((0, "reminder"), (3, "due"), (4, "overdue"), (9, "escalation")):
        report = sync_alerts(day(k), repo)
        assert only(repo).level == level and report.by_level == {level: 1}
    a = only(repo)
    history = get_alert_history(a.id, repo)
    assert [h.action for h in history] == ["raised", "level_changed", "level_changed", "level_changed"]
    assert [h.note for h in history[1:]] == ["Niveau rappel → échéance.", "Niveau échéance → retard.",
                                             "Niveau retard → escalade."]
    assert all(h.by is None for h in history)       # system entries
    assert [e.payload["change"] for e in events] == ["raised", "level_changed", "level_changed", "level_changed"]
    assert a.audience == ["director_general"] and a.status == "new"


def test_days_without_a_level_change_publish_nothing(events):
    repo = InMemoryRepository([j120_in(5)])
    sync_alerts(day(0), repo)                        # reminder, 5 days left
    sync_alerts(day(1), repo)                        # still reminder, 4 days left
    assert len(events) == 1 and actions(repo, only(repo).id) == ["raised"]
    assert only(repo).days_left == 4


@pytest.mark.parametrize("offset,level", [(-1, "reminder"), (0, "due"), (1, "overdue")])
def test_boundary_days_around_j120(offset, level):
    repo = InMemoryRepository([j120_in(10)])         # J120 on day 10
    a = sync_alerts(day(10 + offset), repo)
    assert only(repo).level == level and a.active == 1
    assert only(repo).days_left == -offset


def test_acknowledged_alert_that_escalates_becomes_new_again():
    repo = InMemoryRepository([j120_in(1)])
    sync_alerts(day(0), repo)
    acknowledge_alert(only(repo).id, "Responsable achats", None, repo)
    sync_alerts(day(1), repo)                        # reminder -> due
    a = only(repo)
    assert a.status == "new" and a.level == "due"
    assert actions(repo, a.id) == ["raised", "acknowledged", "level_changed"]
    assert "redevient nouvelle" in get_alert_history(a.id, repo)[-1].note


# ---- resolution ----------------------------------------------------------------------------
def test_resolved_when_the_contract_is_signed():
    repo = InMemoryRepository([j120_in(2, 10, "approved_waiting_signature", evaluation_report=-40,
                                       commission_submission=-30, board_date=-20)])
    sync_alerts(day(0), repo)
    record_event(LifecycleEvent(lot_id="10", step="signature_date", on=day(0), recorded_by="DG", confirmed=True),
                 day(0), repo)
    report = sync_alerts(day(0), repo)
    a = only(repo)
    assert report.resolved == 1 and a.status == "resolved" and a.resolved_at.date() == day(0)
    assert get_alert_history(a.id, repo)[-1].note == "Contrat signé : alerte close."
    assert sync_alerts(day(1), repo).resolved == 0   # stays resolved, no new history
    assert actions(repo, a.id) == ["raised", "resolved"]


def test_resolved_when_the_step_is_recorded():
    # art. 72: commission file submitted 18 days ago, no opinion -> deadline in 2 days
    t = lot(5, "at_commission", opening=-70, sent_for_evaluation=-60, evaluation_report=-25,
            commission_submission=-18)
    repo = InMemoryRepository([t])
    sync_alerts(day(0), repo)
    art72 = only(repo, n=5)
    assert art72.milestone == "control_commission_opinion" and art72.kind == "legal"
    record_event(LifecycleEvent(lot_id="5", step="board_date", on=day(0), recorded_by="Secrétariat CA",
                                confirmed=True), day(0), repo)
    sync_alerts(day(0), repo)
    a = repo.get_alert(art72.id)
    assert a.status == "resolved"
    assert get_alert_history(a.id, repo)[-1].note.startswith("Avis de la commission ou séance du CA")


def test_checkpoint_resolves_once_passed():
    repo = InMemoryRepository([lot(3, "opened", opening=-60)])   # J60 tomorrow
    sync_alerts(day(0), repo)
    assert only(repo).milestone == "j60"
    sync_alerts(day(2), repo)                         # J60 passed: a checkpoint has no overdue
    assert only(repo).status == "resolved"
    assert get_alert_history(only(repo).id, repo)[-1].note == "Jalon J60 passé : alerte close."


def test_resolved_alert_that_comes_back_is_seen_again(events):
    t = j120_in(3)
    repo = InMemoryRepository([t])
    sync_alerts(day(0), repo)
    del repo.lots[t.id]                               # lot gone from the data (e.g. a bad import)
    sync_alerts(day(0), repo)
    assert only(repo).status == "resolved"
    repo.lots[t.id] = t
    report = sync_alerts(day(1), repo)
    a = only(repo)
    assert report.seen_again == 1 and a.status == "new" and a.resolved_at is None
    assert actions(repo, a.id) == ["raised", "resolved", "seen_again"]
    assert events[-1].payload["change"] == "seen_again"


# ---- acknowledge -------------------------------------------------------------------------
def test_acknowledge_keeps_history_and_survives_next_sync(events):
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    a = only(repo)
    now = datetime(2026, 11, 27, 10, 15, tzinfo=UTC)
    acked = acknowledge_alert(a.id, "  Responsable achats ", " relance du rapport ", repo, now=now)
    assert acked.status == "acknowledged" and len(events) == 1      # acknowledging publishes nothing
    sync_alerts(day(0), repo)
    assert only(repo).status == "acknowledged"
    (raised, ack) = get_alert_history(a.id, repo)
    assert (ack.action, ack.by, ack.note, ack.at) == ("acknowledged", "Responsable achats", "relance du rapport", now)


def test_acknowledge_rejections():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    a = only(repo)
    with pytest.raises(AlertRejected, match="by est obligatoire"):
        acknowledge_alert(a.id, "   ", None, repo)
    with pytest.raises(AlertNotFound):
        acknowledge_alert(999, "X", None, repo)
    acknowledge_alert(a.id, "X", None, repo)
    with pytest.raises(AlertRejected, match="déjà prise en compte"):
        acknowledge_alert(a.id, "Y", None, repo)
    repo.lots.clear()
    sync_alerts(day(1), repo)
    with pytest.raises(AlertRejected, match="close"):
        acknowledge_alert(a.id, "X", None, repo)
    with pytest.raises(AlertNotFound):
        get_alert_history(999, repo)


# ---- listing and guards ----------------------------------------------------------------------
def test_list_filters_and_order():
    repo = InMemoryRepository([j120_in(3, 1), j120_in(-30, 2, "approved_waiting_signature", board_date=-60),
                               j120_in(0, 3)])
    sync_alerts(day(0), repo)
    assert [(a.n, a.level) for a in list_stored_alerts(repo=repo)] == [(2, "escalation"), (3, "due"),
                                                                         (1, "reminder")]
    assert [a.n for a in list_stored_alerts(level="due", repo=repo)] == [3]
    assert [a.n for a in list_stored_alerts(n=1, repo=repo)] == [1]
    acknowledge_alert(only(repo, n=2).id, "DG", None, repo)
    assert [a.n for a in list_stored_alerts(status="new", repo=repo)] == [3, 1]


def test_sync_refuses_to_go_back_in_time():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(2), repo)
    with pytest.raises(ValueError, match="à l'envers"):
        sync_alerts(day(1), repo)


def test_json_store_cannot_store_alerts():
    from modules.proc_contracts.adapters.json_files import JsonRepository
    from modules.proc_contracts.contract import ReadOnlyStore
    js = JsonRepository()
    assert js.list_stored_alerts() == [] and js.get_alert(1) is None and js.alert_history(1) == []
    with pytest.raises(ReadOnlyStore):
        js.save_alerts([])
