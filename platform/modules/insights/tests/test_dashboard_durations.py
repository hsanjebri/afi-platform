from modules.insights.dashboard_plan import build_durations
from modules.insights.tests.dashboard_helpers import context, lot

STEP_ORDER = ["opening", "sent_for_evaluation", "evaluation_report", "commission_submission", "board_date",
              "signature_date"]


def by_step(result):
    return {s.step: s for s in result.steps}


def lots_with_opening_to_sent(days: list[int]):
    """One tender per duration: tuneps 0 -> opening `d` days later -> sent 0 days after opening (so only the
    tuneps->opening transition varies)."""
    return [lot(100 + i, tuneps_insertion=-100, opening=-100 + d) for i, d in enumerate(days)]


def test_empty_portfolio_has_six_steps_with_no_cases():
    r = build_durations(context([]))
    assert [s.step for s in r.steps] == STEP_ORDER
    assert all(s.cases == 0 and s.thin and s.values == [] and s.median is None and s.min is None for s in r.steps)
    assert r.heading.key == "durations.empty"
    assert r.thin_threshold == 5


def test_four_cases_are_thin_with_values_and_no_median():
    r = build_durations(context(lots_with_opening_to_sent([4, 2, 9, 7])))
    s = by_step(r)["opening"]
    assert s.cases == 4 and s.thin
    assert s.values == [2, 4, 7, 9]
    assert s.median is s.p25 is s.p75 is None
    assert (s.min, s.max) == (2, 9)
    assert r.heading.key == "durations.allThin"
    assert r.heading.params == {"cases": 4}


def test_five_cases_make_a_range_with_lower_quantiles():
    r = build_durations(context(lots_with_opening_to_sent([10, 20, 30, 40, 50])))
    s = by_step(r)["opening"]
    assert s.cases == 5 and not s.thin and s.values == []
    # quantile(method="lower") of [10..50]: 25% -> index 1.0 -> 20; 50% -> 30; 75% -> index 3.0 -> 40
    assert (s.p25, s.median, s.p75) == (20, 30, 40)
    assert (s.min, s.max) == (10, 50)


def test_quantiles_are_observed_values_with_lower_method():
    r = build_durations(context(lots_with_opening_to_sent([1, 2, 3, 4, 5, 6])))
    s = by_step(r)["opening"]
    # positions: 25% -> 1.25 -> lower 2; 50% -> 2.5 -> lower 3; 75% -> 3.75 -> lower 4
    assert (s.p25, s.median, s.p75) == (2, 3, 4)


def test_five_differently_dated_lots_of_one_tender_make_a_range():
    lots = [lot(7, lot_index=i + 1, tuneps_insertion=-100, opening=-100 + 10 * (i + 1)) for i in range(5)]
    s = by_step(build_durations(context(lots)))["opening"]
    assert s.cases == 5 and not s.thin
    assert s.median == 30


def test_five_lots_of_one_tender_with_identical_dates_are_one_case():
    lots = [lot(7, lot_index=i + 1, tuneps_insertion=-100, opening=-90) for i in range(5)]
    s = by_step(build_durations(context(lots)))["opening"]
    assert s.cases == 1 and s.thin and s.values == [10]


def test_negative_duration_is_excluded_and_listed():
    lots = [lot(1, tuneps_insertion=-50, opening=-60), lot(2, tuneps_insertion=-50, opening=-40)]
    r = build_durations(context(lots))
    s = by_step(r)["opening"]
    assert s.cases == 1 and s.values == [10]
    assert [(a.n, a.step, a.days) for a in r.anomalies] == [(1, "opening", -10)]


def test_slowest_step_has_largest_median_and_ties_go_to_the_earliest_step():
    lots = []
    for i in range(5):
        lots.append(lot(200 + i, tuneps_insertion=-100, opening=-90, sent_for_evaluation=-80,
                        evaluation_report=-70 + i))
    # opening: 10 days x5; sent_for_evaluation: 10 days x5; evaluation_report: 10+i days (median 12)
    r = build_durations(context(lots))
    assert r.heading.key == "durations.slowest"
    assert r.heading.params == {"step": "evaluation_report", "median": 12, "cases": 5}
    tie = [lot(300 + i, tuneps_insertion=-100, opening=-90, sent_for_evaluation=-80) for i in range(5)]
    r = build_durations(context(tie))
    assert r.heading.params == {"step": "opening", "median": 10, "cases": 5}


def test_heading_slowest_ignores_thin_steps():
    lots = [lot(400 + i, tuneps_insertion=-100, opening=-90) for i in range(5)]
    lots.append(lot(450, opening=-90, sent_for_evaluation=-10))  # one huge thin case
    r = build_durations(context(lots))
    assert r.heading.params["step"] == "opening"


def test_only_selected_lots_are_measured():
    from modules.insights.contract import DashboardFilters
    lots = [lot(1, zone="Nord", tuneps_insertion=-100, opening=-90), lot(2, zone="Sud", tuneps_insertion=-100,
                                                                         opening=-80)]
    r = build_durations(context(lots, filters=DashboardFilters(zone="Sud")))
    assert by_step(r)["opening"].values == [20]
