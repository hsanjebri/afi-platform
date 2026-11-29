"""Deadline counting: calendar and working days, Tunisian holidays, suspensions (#46, #79)."""
from datetime import date

import pytest

from modules.proc_rules.adapters.holidays import get_holidays
from modules.proc_rules.adapters.yaml_catalogue import get_catalogue
from modules.proc_rules.contract import Suspension, add_days, deadline_for, is_working_day

MON_4_MAY_2026 = date(2026, 5, 4)   # Friday 1 May is Labour Day


# ---- working days -------------------------------------------------------------------
@pytest.mark.parametrize("d,working", [
    (date(2026, 11, 27), True),     # Friday
    (date(2026, 11, 28), False),    # Saturday
    (date(2026, 11, 29), False),    # Sunday
    (date(2026, 5, 1), False),      # Fête du travail (fixed)
    (date(2026, 12, 17), False),    # Fête de la révolution (fixed, to confirm)
    (date(2026, 5, 27), False),     # Aïd el-Idha 2026 (lunar, estimated)
    (date(2026, 5, 26), True),
])
def test_is_working_day(d, working):
    assert is_working_day(d) is working


def test_holiday_file_is_labelled():
    cal = get_holidays()
    assert cal.status == "to_confirm" and cal.covers(2026) and cal.covers(2027) and not cal.covers(2025)
    assert cal.holiday(date(2026, 3, 21)) == ("Aïd el-Fitr (2e jour)", True)
    assert cal.holiday(date(2027, 5, 1)) == ("Fête du travail", False)


@pytest.mark.parametrize("start,days,expected", [
    (date(2026, 11, 26), 1, date(2026, 11, 27)),     # Thursday + 1 working day = Friday
    (date(2026, 11, 26), 2, date(2026, 11, 30)),     # skips the weekend
    (date(2026, 11, 26), 3, date(2026, 12, 1)),
    (date(2026, 11, 27), 0, date(2026, 11, 27)),     # zero days: the start itself
    (date(2026, 4, 30), 1, date(2026, 5, 4)),        # skips 1 May then the weekend
    (MON_4_MAY_2026, -3, date(2026, 4, 28)),         # 3 working days before, across 1 May
    (date(2026, 12, 18), -1, date(2026, 12, 16)),    # the day before 17 December is skipped
])
def test_working_day_counts(start, days, expected):
    r = add_days(start, days, "working")
    assert r.value == expected and r.status == "to_confirm" and "holidays_to_confirm" in r.flags


def test_calendar_counts_ignore_holidays_but_say_when_the_end_is_closed():
    r = add_days(date(2026, 11, 7), 20, "calendar")
    assert r.value == date(2026, 11, 27) and r.status == "active" and r.flags == []
    closed = add_days(date(2026, 11, 8), 20, "calendar")          # lands on Saturday 28 November
    assert closed.value == date(2026, 11, 28) and "deadline_on_closed_day" in closed.flags


def test_estimated_and_unknown_years_are_flagged():
    assert "estimated_holiday_in_window" in add_days(date(2026, 5, 25), 3, "working").flags
    old = add_days(date(2025, 12, 30), 3, "working")
    assert "holidays_unknown_for_year:2025" in old.flags and "holidays_unknown_for_year:2026" not in old.flags


# ---- suspensions -----------------------------------------------------------------------
def suspension(start, end, document="Décision n° 12/2026", by="Directeur des achats"):
    return Suspension(start=start, end=end, document=document, validated_by=by)


def test_validated_suspension_stops_the_clock():
    s = suspension(date(2026, 11, 10), date(2026, 11, 14))          # 5 days inside the window
    r = add_days(date(2026, 11, 7), 20, "calendar", [s])
    assert r.value == date(2026, 12, 2) and r.details["suspended_days"] == 5 and "suspension_days:5" in r.flags


def test_suspension_without_document_or_validator_is_ignored():
    for s in (suspension(date(2026, 11, 10), date(2026, 11, 14), document=None),
              suspension(date(2026, 11, 10), date(2026, 11, 14), by="  ")):
        r = add_days(date(2026, 11, 7), 20, "calendar", [s])
        assert r.value == date(2026, 11, 27) and "suspension_ignored_no_validated_document" in r.flags


def test_suspension_outside_or_across_the_window():
    after = suspension(date(2026, 12, 10), date(2026, 12, 20))
    assert add_days(date(2026, 11, 7), 20, "calendar", [after]).value == date(2026, 11, 27)
    across = suspension(date(2026, 11, 25), date(2026, 11, 29))     # starts inside, runs past the end
    assert add_days(date(2026, 11, 7), 20, "calendar", [across]).value == date(2026, 12, 2)


def test_suspension_with_working_days_and_backwards():
    s = suspension(date(2026, 11, 30), date(2026, 12, 1))           # Monday and Tuesday
    assert add_days(date(2026, 11, 26), 3, "working", [s]).value == date(2026, 12, 3)
    back = add_days(MON_4_MAY_2026, -3, "working", [suspension(date(2026, 4, 29), date(2026, 4, 29))])
    assert back.value == date(2026, 4, 28) and "suspension_not_applied_backwards" in back.flags


# ---- catalogue rules ------------------------------------------------------------------
def test_working_day_rule_is_counted_in_working_days():
    """#79 regression: art. 51 is declared in working days; it was only ever counted in calendar days."""
    r = deadline_for("simplified_commission_invitation", MON_4_MAY_2026)
    assert r.value == date(2026, 4, 28)                              # calendar arithmetic gave 1 May
    assert r.details["day_type"] == "working" and r.source == "Art. 51" and r.kind == "legal"
    assert {"to_confirm", "holidays_to_confirm"} <= set(r.flags)


def test_calendar_rule_and_unspecified_day_type():
    art58 = deadline_for("opening_commission_invitation", MON_4_MAY_2026)   # 3 calendar days before
    assert art58.value == date(2026, 5, 1) and "day_type_unspecified" not in art58.flags
    art101 = deadline_for("works_statement_acceptance", date(2026, 11, 20))
    assert art101.value == date(2026, 11, 28) and "day_type_unspecified" in art101.flags


def test_special_case_period():
    assert deadline_for("payment_order", date(2026, 11, 2)).value == date(2026, 12, 2)
    assert deadline_for("payment_order", date(2026, 11, 2), special_case=True).value == date(2026, 12, 17)


def test_every_catalogue_deadline_can_be_computed():
    trigger = date(2026, 11, 2)
    for rule_id, raw in get_catalogue().deadlines.items():
        r = deadline_for(rule_id, trigger)
        if "reading" in raw and raw["reading"] != "period":
            assert r.value is None and "legal_reading_pending" in r.flags, rule_id
        elif raw.get("days") is None:
            assert r.value is None and "no_uniform_period" in r.flags, rule_id
        elif raw.get("kind") == "internal":  # no value until a person validates the rule (#62)
            assert r.value is None and "internal_rule_inactive" in r.flags, rule_id
        else:
            assert isinstance(r.value, date), rule_id
            assert r.details["days"] == raw["days"] and r.rule_id == rule_id
        assert r.source and r.kind in ("legal", "contractual", "internal", "recommendation")


def test_unknown_rule_raises():
    with pytest.raises(KeyError):
        deadline_for("nope", date(2026, 11, 2))
