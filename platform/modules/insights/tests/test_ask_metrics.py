"""Metric computations, on a hand-counted fixture of contract lots (no I/O).

Fixture (as of AS_OF; J120 = opening + 121 days, J120 - 45 = opening + 76 days):
  1.1, 1.2  published, opening -130 (expired), Sfax
  2         at_commission, opening -200 (expired), Sfax (written "ولاية صفاقس")
  3         under_evaluation, opening -100 (J120 - 45 reached, not expired), Sfax (written "Sfax")
  4         opened, opening -5, Tunis
  5         signed, opening -300 (expired date but signed), Sfax
  6         unsuccessful, opening -250, Sfax
  7         not_launched, no opening, Sfax
  8         published, opening -5, governorate text that resolves to nothing
Late tenders: {1, 2} = 2 tenders over 3 lots. Open tenders: {1, 2, 3, 4, 8} = 5. Near J120: lot 3 only = 1."""
import pytest

from modules.insights import ask_metrics as m
from modules.insights.contract import AskFilters, GovernorateRef, ZoneRef
from modules.insights.tests.dashboard_helpers import AS_OF, lot

SFAX = GovernorateRef(code=20, fr="Sfax", ar="صفاقس")
TUNIS = GovernorateRef(code=1, fr="Tunis", ar="تونس")

FIXTURE = [
    lot(1, "published", 1, opening=-130, governorate="صفاقس", zone="Z1", nature="AO"),
    lot(1, "published", 2, opening=-130, governorate="صفاقس", zone="Z1", nature="AO"),
    lot(2, "at_commission", opening=-200, governorate="ولاية صفاقس", zone="Z1", nature="AO"),
    lot(3, "under_evaluation", opening=-100, governorate="Sfax", zone="Z2", nature="AO"),
    lot(4, "opened", opening=-5, governorate="تونس", zone="Z3", nature="CONS"),
    lot(5, "signed", opening=-300, signature_date=-100, governorate="Sfax", zone="Z1", nature="AO"),
    lot(6, "unsuccessful", opening=-250, governorate="Sfax", zone="Z1", nature="AO"),
    lot(7, "not_launched", governorate="Sfax", zone="Z1", nature="AO"),
    lot(8, "published", opening=-5, governorate="Sfaks", zone="Z4", nature="AO"),
]


def test_late_hand_count():
    assert m.late_tenders(FIXTURE, AS_OF) == (2, 3)


def test_open_tenders_hand_count():
    assert m.open_tenders(FIXTURE, AS_OF) == (5, 6)


def test_late_boundary_on_j120_day():
    one = [lot(1, "published", opening=-121)]          # J120 = AS_OF
    assert m.late_tenders(one, AS_OF) == (0, 0)
    assert m.late_tenders([lot(1, "published", opening=-122)], AS_OF) == (1, 1)   # J120 = the day before


def test_near_j120_hand_count_and_boundary():
    assert m.near_j120_lots(FIXTURE, AS_OF) == (1, 1)
    on = lot(1, "published", opening=-76)               # J120 - 45 = AS_OF
    day_before = lot(2, "published", opening=-75)       # J120 - 45 = tomorrow
    last_day = lot(3, "published", opening=-121)        # J120 = AS_OF, still valid
    expired = lot(4, "published", opening=-122)
    assert m.near_j120_lots([on, day_before, last_day, expired], AS_OF) == (2, 2)


def test_avg_evaluation_hand_value():
    def lots(*gaps, report_shift=0):
        return [lot(i + 1, "evaluated", sent_for_evaluation=-20, evaluation_report=-20 + g + report_shift)
                for i, g in enumerate(gaps)]
    assert m.avg_evaluation_days(lots(3, 4, 8), AS_OF) == (5.0, 3)
    assert m.avg_evaluation_days(lots(1, 2), AS_OF) == (1.5, 2)
    assert m.avg_evaluation_days(lots(1, 2, 2), AS_OF) == (1.7, 3)      # 1.666.. rounds to 1.7
    negative = lot(8, "evaluated", sent_for_evaluation=-10, evaluation_report=-12)
    future = lot(9, "evaluated", sent_for_evaluation=-10, evaluation_report=2)
    assert m.avg_evaluation_days(lots(1, 2) + [negative, future], AS_OF) == (1.5, 2)


def test_avg_evaluation_half_up():
    two = [lot(1, "evaluated", sent_for_evaluation=-20, evaluation_report=-19),
           lot(2, "evaluated", sent_for_evaluation=-20, evaluation_report=-18)]
    twenty = [lot(i, "evaluated", sent_for_evaluation=-30, evaluation_report=-30 + (1 if i <= 10 else 2))
              for i in range(1, 21)]
    assert m.avg_evaluation_days(two, AS_OF)[0] == 1.5
    assert m.avg_evaluation_days(twenty, AS_OF)[0] == 1.5


def test_avg_evaluation_no_case_is_none():
    assert m.avg_evaluation_days(FIXTURE, AS_OF) == (None, 0)
    assert m.avg_evaluation_days([], AS_OF) == (None, 0)


def test_governorate_filter_by_code():
    got = m.select(FIXTURE, AskFilters(governorate=SFAX))
    assert sorted(x.id for x in got) == ["1.1", "1.2", "2", "3", "5", "6", "7"]
    assert "8" not in [x.id for x in got]


def test_zone_filter_by_whole_ref():
    ref = ZoneRef(zone="Z1", governorate=SFAX, governorate_text=None)
    assert sorted(x.id for x in m.select(FIXTURE, AskFilters(zone=ref))) == ["1.1", "1.2", "2", "5", "6", "7"]
    other = ZoneRef(zone="Z1", governorate=TUNIS, governorate_text=None)
    assert m.select(FIXTURE, AskFilters(zone=other)) == []
    raw = ZoneRef(zone="Z4", governorate=None, governorate_text="Sfaks")
    assert [x.id for x in m.select(FIXTURE, AskFilters(zone=raw))] == ["8"]
    wrong_raw = ZoneRef(zone="Z4", governorate=None, governorate_text="Other")
    assert m.select(FIXTURE, AskFilters(zone=wrong_raw)) == []


def test_procedure_filter():
    assert [x.id for x in m.select(FIXTURE, AskFilters(procedure="CONS"))] == ["4"]


def test_step_filter():
    assert sorted(x.id for x in m.select(FIXTURE, AskFilters(step="published"))) == ["1.1", "1.2", "8"]
    assert m.open_tenders(m.select(FIXTURE, AskFilters(step="published")), AS_OF) == (2, 3)


@pytest.mark.parametrize("start,end,expected", [
    ("2026-08", "2026-11", 3),      # lots 3 (August), 4 and 8 (November)
    ("2026-11", "2026-11", 2),      # lots 4 and 8
    ("2026-07", "2026-07", 1),      # tender 1 (July): 1.1 and 1.2 are one tender
])
def test_period_filter(start, end, expected):
    got = m.select(FIXTURE, AskFilters(start=start, end=end))
    assert m.open_tenders(got, AS_OF)[0] == expected
