"""The dated step plan: only rules the catalogue holds are dated; every other step has no date and says why."""
from datetime import date

import pytest

from modules.proc_preparation.steps import build_steps

ORDER = ["publication", "commission_invitation", "opening", "evaluation", "approval", "notification",
         "j60", "j90", "j120"]


def by_step(opening, procedure="simplified"):
    return {s.step: s for s in build_steps(opening, procedure)}


def test_the_nine_steps_come_in_time_order():
    assert [s.step for s in build_steps(date(2026, 12, 7), "simplified")] == ORDER


def test_invitation_minus_3_working_days_skips_weekend():
    # Monday 7 December 2026: Friday 4, Thursday 3, Wednesday 2 (Saturday and Sunday do not count)
    step = by_step(date(2026, 12, 7))["commission_invitation"]
    assert step.due == date(2026, 12, 2) and step.rule_id == "simplified_commission_invitation"
    assert step.label == "legal" and "to_confirm" in step.flags


def test_invitation_crosses_aid_2026_03_20_21():
    # Monday 23 March 2026: the Aïd days (Friday 20, Saturday 21) are skipped, so the third working day back is Tuesday 17
    step = by_step(date(2026, 3, 23))["commission_invitation"]
    assert step.due == date(2026, 3, 17)
    assert "estimated_holiday_in_window" in step.flags


def test_calendar_invitation_for_non_simplified():
    step = by_step(date(2026, 12, 22), "open_tender")["commission_invitation"]
    assert step.rule_id == "opening_commission_invitation" and step.due == date(2026, 12, 19)  # 3 calendar days


def test_undetermined_procedure_gives_no_invitation_date():
    step = by_step(date(2026, 12, 22), None)["commission_invitation"]
    assert step.due is None and step.reason_if_none == "procedure_to_confirm" and step.rule_id is None


def test_j120_is_opening_plus_121():
    steps = by_step(date(2026, 12, 22))
    assert steps["j60"].due == date(2027, 2, 21)    # opening + 61
    assert steps["j90"].due == date(2027, 3, 23)    # opening + 91
    assert steps["j120"].due == date(2027, 4, 22)   # opening + 121
    assert {steps[k].label for k in ("j60", "j90", "j120")} == {"contractual"}


def test_holidays_unknown_year_2028_flags():
    step = by_step(date(2028, 5, 10))["commission_invitation"]
    assert step.due is not None and "holidays_unknown_for_year:2028" in step.flags and "to_confirm" in step.flags


@pytest.mark.parametrize("name,reason", [("publication", "no_uniform_period"), ("approval", "no_rule_in_catalogue"),
                                         ("notification", "no_rule_in_catalogue")])
def test_publication_approval_notification_have_no_date_and_reason(name, reason):
    step = by_step(date(2026, 12, 22))[name]
    assert step.due is None and step.reason_if_none == reason and "to_confirm" in step.flags


def test_evaluation_inactive():
    step = by_step(date(2026, 12, 22))["evaluation"]
    assert step.due is None and step.reason_if_none == "inactive_until_afi_note" and step.flags == ["inactive"]
    assert step.label == "internal" and step.rule_id == "evaluation_target"


def test_no_opening_no_dates():
    steps = build_steps(None, "simplified")
    assert [s.due for s in steps] == [None] * 9
    assert {s.reason_if_none for s in steps if s.step in ("opening", "commission_invitation", "j60", "j90", "j120",
                                                           "publication")} == {"planned_opening_unknown"}


def test_a_step_never_carries_a_date_and_a_reason():
    for opening in (None, date(2026, 12, 22)):
        for s in build_steps(opening, "simplified"):
            assert (s.due is None) == (s.reason_if_none is not None)
