from modules.proc_contracts.contract import STEPS
from modules.proc_or import contract
from modules.proc_or.tests.helpers import AS_OF, lot

TARGETS = list(STEPS[1:])


def _days(res, step):
    return next(s.days for s in res.steps if s.step == step)


def test_empty_lots_give_every_step_empty():
    res = contract.observed_step_durations([])
    assert [s.step for s in res.steps] == TARGETS and len(res.steps) == 6
    assert all(s.days == [] for s in res.steps)
    assert res.anomalies == []


def test_lots_of_one_tender_with_same_dates_count_once():
    lots = [lot(1, "opened", 1, tuneps_insertion=-30, opening=-20),
            lot(1, "opened", 2, tuneps_insertion=-30, opening=-20)]
    assert _days(contract.observed_step_durations(lots), "opening") == [10]


def test_five_differently_dated_lots_of_one_tender_are_five_cases():
    lots = [lot(1, "opened", k, tuneps_insertion=-60, opening=-50 + k) for k in range(1, 6)]
    res = contract.observed_step_durations(lots)
    days = _days(res, "opening")
    assert days == sorted(days) and len(days) == 5
    assert len(days) >= res.thin_threshold


def test_negative_duration_is_excluded_and_listed():
    res = contract.observed_step_durations([lot(7, "opened", tuneps_insertion=-10, opening=-20)])
    assert _days(res, "opening") == []
    assert [(a.n, a.step, a.days) for a in res.anomalies] == [(7, "opening", -10)]


def test_as_of_hides_transition_ending_after_it_and_keeps_one_ending_on_it():
    lots = [lot(1, "opened", tuneps_insertion=-30, opening=0),
            lot(2, "opened", tuneps_insertion=-30, opening=5)]
    res = contract.observed_step_durations(lots, AS_OF)
    assert _days(res, "opening") == [30]


def test_thin_threshold_is_five():
    assert contract.observed_step_durations([]).thin_threshold == 5
