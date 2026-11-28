from datetime import date

from modules.insights.contract import DashboardFilters
from modules.insights.dashboard_plan import build_plan_gaps
from modules.insights.tests.dashboard_helpers import AS_OF, context, lot, match, plan_item
from modules.proc_contracts.contract import StepGap


def off(year: int, month: int, day: int = 15) -> int:
    return (date(year, month, day) - AS_OF).days


def gap(step: str, tracked: str | None, planned=None, actual=None, months_late=None) -> StepGap:
    return StepGap(step=step, tracked_step=tracked, planned=planned, actual=actual, months_late=months_late)


def step_of(gaps, key: str):
    return next(s for s in gaps.steps if s.step == key)


def rows(gaps, key: str):
    return {r.n: r for r in step_of(gaps, key).rows}


def test_launch_gap_is_positive_zero_negative_and_crosses_a_year_boundary():
    lots = [lot(1, plan_month=off(2026, 3), tuneps_insertion=off(2026, 5)),
            lot(2, plan_month=off(2026, 3), tuneps_insertion=off(2026, 3, 28)),
            lot(3, plan_month=off(2026, 5), tuneps_insertion=off(2026, 2)),
            lot(4, plan_month=off(2025, 11), tuneps_insertion=off(2026, 2))]
    g = build_plan_gaps(context(lots))
    r = rows(g, "launch")
    assert (r[1].months_late, r[2].months_late, r[3].months_late, r[4].months_late) == (2, 0, -3, 3)
    assert r[1].planned_month == "2026-03" and r[1].actual_month == "2026-05"
    assert g.default_step == "launch"
    assert step_of(g, "launch").source == "tracking"
    assert [s.step for s in g.steps] == ["launch", "open_offers", "purchasing_commission",
                                        "send_to_markets_commission"]


def test_launch_without_plan_month_is_kept():
    g = build_plan_gaps(context([lot(1, tuneps_insertion=off(2026, 5))]))
    r = rows(g, "launch")[1]
    assert r.planned_month is None and r.months_late is None and r.reason == "no_planned_month"
    s = step_of(g, "launch")
    assert s.missing_planned == 1 and s.missing_actual == 0


def test_not_started_row_has_reason():
    g = build_plan_gaps(context([lot(1, plan_month=off(2026, 5))]))
    r = rows(g, "launch")[1]
    assert r.reason == "not_started" and r.actual_month is None and r.months_late is None
    s = step_of(g, "launch")
    assert s.missing_actual == 1 and s.overdue_not_started == 1


def test_overdue_not_started_boundary_is_the_current_month():
    lots = [lot(1, plan_month=off(2026, 11, 1)), lot(2, plan_month=off(2026, 10, 30)),
            lot(3, plan_month=off(2026, 12, 1))]
    s = step_of(build_plan_gaps(context(lots)), "launch")
    assert s.missing_actual == 3
    assert s.overdue_not_started == 1  # only October; November (= as_of month) is not overdue


def test_launch_uses_earliest_dates_across_lots_of_a_tender():
    lots = [lot(1, lot_index=1, plan_month=off(2026, 3), tuneps_insertion=off(2026, 6)),
            lot(1, lot_index=2, plan_month=off(2026, 2), tuneps_insertion=off(2026, 4))]
    r = rows(build_plan_gaps(context(lots)), "launch")
    assert len(r) == 1
    assert (r[1].planned_month, r[1].actual_month, r[1].months_late) == ("2026-02", "2026-04", 2)


def link_context(lots, plan, matches, **kw):
    return context(lots, plan=plan, matches=matches, **kw)


def test_only_confirmed_links_are_used_for_linked_steps():
    lots = [lot(1, opening=off(2026, 6)), lot(2, opening=off(2026, 6)), lot(3, opening=off(2026, 6))]
    plan = (plan_item(1, open_offers="2026-05"), plan_item(2, open_offers="2026-05"),
            plan_item(3, open_offers="2026-05"))
    steps = (gap("open_offers", "opening"),)
    matches = [match(1, 1, "confirmed", steps), match(2, 2, "proposed", steps), match(3, None, "unmatched")]
    g = build_plan_gaps(link_context(lots, plan, matches))
    assert list(rows(g, "open_offers")) == [1]
    assert rows(g, "open_offers")[1].months_late == 1
    assert step_of(g, "open_offers").source == "plan_link"


def test_no_confirmed_link_gives_empty_linked_steps_and_launch_still_filled():
    lots = [lot(1, plan_month=off(2026, 2), tuneps_insertion=off(2026, 3))]
    g = build_plan_gaps(context(lots, plan=(plan_item(1, open_offers="2026-05"),),
                                matches=[match(1, 1, "proposed")]))
    for key in ("open_offers", "purchasing_commission", "send_to_markets_commission"):
        s = step_of(g, key)
        assert s.rows == [] and s.heading.key == "planGap.empty" and s.heading.params == {"step": key}
    assert len(step_of(g, "launch").rows) == 1


def test_linked_gap_uses_selected_lots_only():
    lots = [lot(9, lot_index=1, tuneps_insertion=off(2026, 2), opening=off(2026, 2)),
            lot(9, lot_index=2, tuneps_insertion=off(2026, 6), opening=off(2026, 7))]
    plan = (plan_item(4, open_offers="2026-06"),)
    # the tender-wide StepGap (all lots) says February / -4: it must not be read
    entry = match(9, 4, "confirmed", (gap("open_offers", "opening", "2026-06", "2026-02", -4),))
    g = build_plan_gaps(context(lots, plan=plan, matches=[entry],
                                filters=DashboardFilters(start="2026-06", end="2026-06")))
    r = rows(g, "open_offers")[9]
    assert r.actual_month == "2026-07" and r.planned_month == "2026-06" and r.months_late == 1


def test_linked_step_without_planned_month_is_kept():
    lots = [lot(1, opening=off(2026, 6))]
    for planned in ({"open_offers": None}, {}):
        plan = (plan_item(1, **planned),)
        entry = match(1, 1, "confirmed", (gap("open_offers", "opening"),))
        g = build_plan_gaps(context(lots, plan=plan, matches=[entry]))
        r = rows(g, "open_offers")[1]
        assert r.planned_month is None and r.reason == "no_planned_month" and r.months_late is None
        s = step_of(g, "open_offers")
        assert s.missing_planned == 1


def test_linked_step_without_tracked_step_is_not_started():
    lots = [lot(1, opening=off(2026, 6))]
    plan = (plan_item(1, open_offers="2026-05"),)
    for steps in ((), (gap("open_offers", None),)):
        g = build_plan_gaps(context(lots, plan=plan, matches=[match(1, 1, "confirmed", steps)]))
        r = rows(g, "open_offers")[1]
        assert r.reason == "not_started"
        s = step_of(g, "open_offers")
        assert s.missing_actual == 1 and s.overdue_not_started == 1


def test_confirmed_link_to_a_missing_plan_line_is_kept_without_planned_month():
    lots = [lot(1, opening=off(2026, 6))]
    entry = match(1, 99, "confirmed", (gap("open_offers", "opening"),))
    r = rows(build_plan_gaps(context(lots, matches=[entry])), "open_offers")[1]
    assert r.reason == "no_planned_month"


def test_each_linked_step_reads_its_own_tracked_field():
    lots = [lot(1, opening=off(2026, 6), evaluation_report=off(2026, 8), commission_submission=off(2026, 9))]
    plan = (plan_item(1, open_offers="2026-06", purchasing_commission="2026-07",
                      send_to_markets_commission="2026-09"),)
    entry = match(1, 1, "confirmed", (
        gap("open_offers", "opening"), gap("purchasing_commission", "evaluation_report"),
        gap("send_to_markets_commission", "commission_submission")))
    g = build_plan_gaps(context(lots, plan=plan, matches=[entry]))
    assert rows(g, "open_offers")[1].months_late == 0
    assert rows(g, "purchasing_commission")[1].months_late == 1
    assert rows(g, "send_to_markets_commission")[1].months_late == 0


def test_rows_are_ordered_late_first_then_reasons_then_number():
    lots = [lot(1, plan_month=off(2026, 3), tuneps_insertion=off(2026, 4)),      # +1
            lot(2, plan_month=off(2026, 3), tuneps_insertion=off(2026, 7)),      # +4
            lot(3, plan_month=off(2026, 3), tuneps_insertion=off(2026, 1)),      # -2
            lot(4, tuneps_insertion=off(2026, 1)),                               # no planned month
            lot(5, plan_month=off(2026, 3)),                                     # not started
            lot(6, plan_month=off(2026, 5), tuneps_insertion=off(2026, 6))]      # +1
    s = step_of(build_plan_gaps(context(lots)), "launch")
    assert [r.n for r in s.rows] == [2, 1, 6, 3, 4, 5]
    assert s.heading.key == "planGap.late"
    assert s.heading.params == {"late": 3, "total": 6, "step": "launch"}


def test_none_late_heading():
    lots = [lot(1, plan_month=off(2026, 3), tuneps_insertion=off(2026, 3)),
            lot(2, plan_month=off(2026, 3), tuneps_insertion=off(2026, 1))]
    s = step_of(build_plan_gaps(context(lots)), "launch")
    assert s.heading.key == "planGap.noneLate" and s.heading.params == {"total": 2, "step": "launch"}


def test_empty_selection_makes_every_step_empty():
    lots = [lot(1, zone="Nord", plan_month=off(2026, 3), tuneps_insertion=off(2026, 4))]
    plan = (plan_item(1, open_offers="2026-05"),)
    entry = match(1, 1, "confirmed", (gap("open_offers", "opening"),))
    g = build_plan_gaps(context(lots, plan=plan, matches=[entry], filters=DashboardFilters(zone="Sud")))
    assert all(s.rows == [] and s.heading.key == "planGap.empty" for s in g.steps)
