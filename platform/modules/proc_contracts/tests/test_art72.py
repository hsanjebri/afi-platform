"""Art. 72: the 20-day commission opinion deadline starts from the validated complete-file date (#69).
Synthetic lots only."""
from datetime import timedelta

import pytest

from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import EventRejected, LifecycleEvent, snapshot_as_of
from modules.proc_contracts.service import lot_alerts, record_event, replace_all
from modules.proc_contracts.tests.helpers import AS_OF, d, lot


def day(k):
    return AS_OF + timedelta(days=k)


def at_commission(**extra):
    """Submitted to the commission 30 days ago, no opinion yet."""
    return lot(5, "at_commission", tuneps_insertion=-120, opening=-90, sent_for_evaluation=-80,
               evaluation_report=-40, commission_submission=-30, **extra)


def art72(t, as_of=AS_OF):
    found = [a for a in lot_alerts(t, as_of) if a.milestone == "control_commission_opinion"]
    return found[0] if found else None


def record(repo, step, on, **kw):
    return record_event(LifecycleEvent(lot_id="5", step=step, on=on, recorded_by="Secrétariat de la commission",
                                       confirmed=True, **kw), AS_OF, repo)


def test_deadline_counts_from_the_validated_complete_file():
    """#69 regression: before the fix the 20 days ran from the submission (due 10 days ago, escalation)."""
    a = art72(at_commission(commission_file_complete=-17))
    assert a.due == day(3) and a.level == "reminder" and a.days_left == 3
    assert "trigger_is_complete_file" in a.flags and "complete_file_not_validated" not in a.flags
    assert "dossier complet" not in a.message


def test_without_a_validated_file_the_submission_stands_in_and_says_so():
    a = art72(at_commission())
    assert a.due == day(-10) and a.level == "escalation"
    assert {"trigger_is_commission_submission", "complete_file_not_validated"} <= set(a.flags)
    assert "(compté depuis le dépôt, dossier complet non validé)" in a.message
    assert a.kind == "legal" and a.rule_status == "to_confirm" and a.source == "Art. 72"


@pytest.mark.parametrize("filed,days_left,level", [(-15, 5, "reminder"), (-20, 0, "due"), (-21, -1, "overdue")])
def test_boundaries_around_the_20th_day(filed, days_left, level):
    a = art72(at_commission(commission_file_complete=filed))
    assert (a.days_left, a.level) == (days_left, level)


def test_no_alert_once_the_opinion_or_the_board_is_there():
    assert art72(at_commission(commission_file_complete=-17, commission_opinion="Approuvé")) is None
    assert art72(at_commission(commission_file_complete=-17, board_date=-1)) is None


def test_recording_the_complete_file_moves_the_deadline():
    repo = InMemoryRepository([at_commission()])
    rec = record(repo, "commission_file_complete", day(-17))
    assert rec.status_after == "at_commission" and rec.flags == []       # status unchanged, order fine
    t = repo.lots["5"]
    assert t.commission_file_complete == d(-17) and art72(t).due == day(3)


def test_complete_file_needs_a_person_and_a_sensible_date():
    repo = InMemoryRepository([at_commission()])
    with pytest.raises(EventRejected, match="confirmation humaine"):
        record_event(LifecycleEvent(lot_id="5", step="commission_file_complete", on=day(-17), recorded_by="X"),
                     AS_OF, repo)
    with pytest.raises(EventRejected, match="date future"):
        record(repo, "commission_file_complete", day(1))
    rec = record(repo, "commission_file_complete", day(-35))           # before the submission: allowed, flagged
    assert "before_previous_step" in rec.flags


def test_complete_file_before_any_submission_is_flagged_as_missing_steps():
    repo = InMemoryRepository([lot(6, "evaluated", tuneps_insertion=-120, opening=-90, sent_for_evaluation=-80,
                                   evaluation_report=-40)])
    rec = record_event(LifecycleEvent(lot_id="6", step="commission_file_complete", on=day(-17), recorded_by="X",
                                      confirmed=True), AS_OF, repo)
    assert any(f.startswith("missing_earlier_steps:") and "commission_submission" in f for f in rec.flags)
    assert art72(repo.lots["6"]).due == day(3)     # the validated file alone starts the deadline


def test_board_recording_does_not_require_the_complete_file():
    repo = InMemoryRepository([at_commission()])
    rec = record(repo, "board_date", day(-1))
    assert not any("commission_file_complete" in f for f in rec.flags)


def test_reimport_keeps_the_validated_complete_file():
    repo = InMemoryRepository([at_commission()])
    record(repo, "commission_file_complete", day(-17))
    report = replace_all([at_commission()], [], repo, AS_OF)          # AFI's file has no such column
    assert report.reapplied_steps == 1 and repo.lots["5"].commission_file_complete == d(-17)


def test_snapshot_hides_a_later_complete_file():
    t = at_commission(commission_file_complete=-5)
    (s,) = snapshot_as_of([t], day(-10))
    assert s.commission_file_complete is None and s.commission_submission is not None
    assert snapshot_as_of([t], AS_OF)[0].commission_file_complete == d(-5)
