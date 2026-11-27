from datetime import date, datetime, timedelta

import pytest

from modules.proc_rules.contract import AlertPolicy, alert_level, alert_policy, get_deadline

AS_OF = date(2026, 11, 27)


def due_in(days: int) -> date:
    return AS_OF + timedelta(days=days)


def test_policy_reads_catalogue_and_flags_assumption():
    p = alert_policy()
    assert p.reminder_days_before == 5                      # from rules_draft.yaml
    assert p.levels == ["reminder", "due", "overdue", "escalation"]
    assert p.escalation_after_days == 5 and p.status == "to_confirm" and p.kind == "internal"


@pytest.mark.parametrize("days,level", [
    (30, None), (6, None),                       # outside the reminder window
    (5, "reminder"), (1, "reminder"),            # window boundaries
    (0, "due"),
    (-1, "overdue"), (-5, "overdue"),            # escalation boundary
    (-6, "escalation"), (-71, "escalation"),
])
def test_deadline_ladder_boundaries(days, level):
    r = alert_level(due_in(days), AS_OF)
    assert r.value == level and r.details["days_left"] == days


@pytest.mark.parametrize("days,level", [(6, None), (5, "reminder"), (0, "due"), (-1, None), (-30, None)])
def test_checkpoint_only_reminds(days, level):
    assert alert_level(due_in(days), AS_OF, deadline_type="checkpoint").value == level


def test_done_deadline_never_alerts():
    for days in (5, 0, -1, -30):
        assert alert_level(due_in(days), AS_OF, done=True).value is None


def test_datetime_due_and_custom_policy():
    assert alert_level(datetime(2026, 12, 3, 9, 30), AS_OF).value is None     # tender 10: 6 days
    assert alert_level(datetime(2026, 12, 3, 9, 30), date(2026, 11, 28)).value == "reminder"
    strict = AlertPolicy(reminder_days_before=10, escalation_after_days=0, levels=[], source="t")
    assert alert_level(due_in(8), AS_OF, policy=strict).value == "reminder"
    assert alert_level(due_in(-1), AS_OF, policy=strict).value == "escalation"


def test_result_carries_formula_source_and_flags():
    r = alert_level(due_in(3), AS_OF)
    assert "reminder 1 <= d <= 5" in r.formula and "escalation d < -5" in r.formula
    assert r.kind == "internal" and r.status == "to_confirm"
    assert "escalation_after_days_assumed" in r.flags


def test_get_deadline():
    art72 = get_deadline("control_commission_opinion")
    assert (art72.days, art72.kind, art72.status, art72.source) == (20, "legal", "to_confirm", "Art. 72")
    assert get_deadline("evaluation_target").status == "inactive"
    with pytest.raises(KeyError):
        get_deadline("nope")
