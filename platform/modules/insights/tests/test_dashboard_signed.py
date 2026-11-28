from datetime import date

from modules.insights.contract import UNSET, DashboardFilters
from modules.insights.dashboard_plan import build_signed
from modules.insights.tests.dashboard_helpers import AS_OF, context, lot, match, plan_item


def off(year: int, month: int, day: int = 15) -> int:
    """Day offset from AS_OF of a calendar day."""
    return (date(year, month, day) - AS_OF).days


def month_of(series, month: str):
    return next(p for p in series.months if p.month == month)


def test_empty_portfolio_and_empty_plan():
    s = build_signed(context([]))
    assert [p.month for p in s.months] == [f"2026-{m:02d}" for m in range(1, 13)]
    assert all(p.planned == p.approved == p.signed == 0 for p in s.months)
    assert s.heading.key == "signed.empty"
    assert s.reference_month == "2026-11"


def test_period_selecting_no_lot_keeps_planned_line():
    plan = (plan_item(1, publish="2026-06", notify="2026-09"), plan_item(2, publish="2026-06", notify="2026-09"))
    lots = [lot(1, tuneps_insertion=off(2026, 3), board_date=off(2026, 4), signature_date=off(2026, 5))]
    s = build_signed(context(lots, plan=plan, filters=DashboardFilters(start="2026-06", end="2026-06")))
    assert [p.month for p in s.months] == ["2026-06"]  # period set: the axis is the period
    wide = build_signed(context(lots, plan=plan, filters=DashboardFilters(start="2026-06", end="2026-12")))
    assert sum(p.approved for p in wide.months) == sum(p.signed for p in wide.months) == 0
    assert month_of(wide, "2026-09").planned == 2
    assert wide.heading.key == "signed.noTrackedLots"
    assert wide.heading.params == {"plannedToDate": 2, "atMonth": "2026-11"}


def test_consultations_excluded_and_counted():
    plan = (plan_item(1, notify="2026-03"), plan_item(2, kind="consultation", notify="2026-03"))
    s = build_signed(context([], plan=plan))
    assert month_of(s, "2026-03").planned == 1
    assert s.consultations_excluded == 1


def test_plan_line_without_notify_month_is_counted():
    plan = (plan_item(1), plan_item(2, notify=None), plan_item(3, notify="2026-02"))
    s = build_signed(context([], plan=plan))
    assert s.plan_lines_without_month == 2
    assert sum(p.planned for p in s.months) == 1


def test_two_lots_of_one_tender_count_once_and_earliest_board_date_wins():
    lots = [lot(5, lot_index=1, board_date=off(2026, 5), signature_date=off(2026, 7)),
            lot(5, lot_index=2, board_date=off(2026, 3), signature_date=off(2026, 6))]
    s = build_signed(context(lots))
    assert sum(p.approved for p in s.months) == 1
    assert month_of(s, "2026-03").approved == 1
    assert month_of(s, "2026-06").signed == 1
    assert sum(p.signed for p in s.months) == 1


def test_event_in_previous_december_is_not_counted():
    lots = [lot(1, board_date=off(2025, 12, 20), signature_date=off(2025, 12, 28))]
    s = build_signed(context(lots))
    assert sum(p.approved + p.signed for p in s.months) == 0
    assert s.heading.key == "signed.empty"


def test_cumulative_is_monotone_and_equals_running_sum():
    plan = (plan_item(1, notify="2026-02"), plan_item(2, notify="2026-02"), plan_item(3, notify="2026-08"))
    lots = [lot(1, board_date=off(2026, 1), signature_date=off(2026, 2)),
            lot(2, board_date=off(2026, 4), signature_date=off(2026, 9)),
            lot(3, board_date=off(2026, 4))]
    s = build_signed(context(lots, plan=plan))
    for name in ("planned", "approved", "signed"):
        running = 0
        previous = 0
        for p in s.months:
            running += getattr(p, name)
            cum = getattr(p, f"{name}_cum")
            assert cum == running and cum >= previous
            previous = cum
    assert s.months[-1].planned_cum == 3
    assert s.months[-1].approved_cum == 3
    assert s.months[-1].signed_cum == 2
    assert s.heading.key == "signed.progress"
    assert s.heading.params == {"signed": 2, "plannedToDate": 3, "atMonth": "2026-11"}


def test_approvals_without_any_signature_date_use_the_finding_heading():
    lots = [lot(1, board_date=off(2026, 3)), lot(2, board_date=off(2026, 4))]
    s = build_signed(context(lots))
    assert s.heading.key == "signed.noSignatureDates"
    assert s.heading.params["approved"] == 2
    assert s.approved_without_signature == 2


def test_approved_without_signature_counts_tenders_only_without_signature():
    lots = [lot(1, board_date=off(2026, 3), signature_date=off(2026, 4)), lot(2, board_date=off(2026, 3)),
            lot(3, lot_index=1, board_date=off(2026, 3)), lot(3, lot_index=2, board_date=off(2026, 3))]
    assert build_signed(context(lots)).approved_without_signature == 2


def test_zone_filter_drops_unlinked_plan_lines_and_counts_them():
    plan = (plan_item(1, notify="2026-02"), plan_item(2, notify="2026-02"), plan_item(3, notify="2026-02"))
    lots = [lot(10, zone="Nord"), lot(11, zone="Sud"), lot(12, zone="Nord")]
    matches = [match(10, 1), match(11, 2), match(12, 3, status="proposed")]
    s = build_signed(context(lots, plan=plan, matches=matches, filters=DashboardFilters(zone="Nord")))
    assert sum(p.planned for p in s.months) == 1
    assert s.plan_lines_unlinked_excluded == 2


def test_unset_filter_counts_as_a_filter_for_plan_lines():
    plan = (plan_item(1, notify="2026-02"),)
    s = build_signed(context([lot(10)], plan=plan, filters=DashboardFilters(directorate=UNSET)))
    assert s.plan_lines_unlinked_excluded == 1


def test_confirmed_entry_without_plan_n_is_unlinked():
    plan = (plan_item(1, notify="2026-02"),)
    s = build_signed(context([lot(10, zone="Nord")], plan=plan, matches=[match(10, None)],
                             filters=DashboardFilters(zone="Nord")))
    assert s.plan_lines_unlinked_excluded == 1


def test_plan_line_without_publish_month_with_period_is_counted():
    plan = (plan_item(1, notify="2026-02"), plan_item(2, publish="2026-02", notify="2026-03"),
            plan_item(3, publish="2025-12", notify="2026-03"))
    s = build_signed(context([], plan=plan, filters=DashboardFilters(start="2026-01", end="2026-06")))
    assert s.plan_lines_without_publish_month == 1
    assert sum(p.planned for p in s.months) == 1
    assert month_of(s, "2026-03").planned == 1


def test_reference_month_is_clamped_to_the_axis():
    after = build_signed(context([], filters=DashboardFilters(start="2026-01", end="2026-06")))
    assert after.reference_month == "2026-06"
    before = build_signed(context([], filters=DashboardFilters(start="2027-01", end="2027-06")))
    assert before.reference_month == "2027-01"


def test_planned_to_date_is_read_at_the_reference_month():
    plan = (plan_item(1, notify="2026-05"), plan_item(2, notify="2026-12"))
    lots = [lot(1, board_date=off(2026, 5), signature_date=off(2026, 6))]
    s = build_signed(context(lots, plan=plan))
    assert s.heading.params == {"signed": 1, "plannedToDate": 1, "atMonth": "2026-11"}
