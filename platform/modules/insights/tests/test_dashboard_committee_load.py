"""Committee load: one point per session, a capacity step, and a restricted reader who never runs the solver."""
from modules.insights.dashboard_phase2 import committee_load_from, load_committee, rassed_phase_two
import pytest

from modules.insights.contract import DashboardFilters
from modules.insights.tests.dashboard_helpers import AS_OF, run_info, session_load
from modules.proc_or import contract as proc_or
from modules.proc_or.contract import CurrentPractice, ORSettings, ScheduleResult


def result(load, current=None, status="OPTIMAL") -> ScheduleResult:
    return ScheduleResult(
        solver_status=status, assignments=[], expired_count=0, expired_weight_kdt=0,
        total_weighted_waiting=0, already_expired=[], session_load=list(load), run=run_info(),
        current_practice=None if current is None else CurrentPractice(
            assignments=[], expired_count=0, expired_weight_kdt=0, total_weighted_waiting=0,
            session_load=list(current), saved_by_optimisation=[], lost_by_optimisation=[]))


def test_session_at_capacity_is_full():
    chart = committee_load_from(result([session_load("commission", 7, 5, 5)]), ORSettings())
    assert chart.optimised[0].full is True
    assert chart.full_sessions == 1
    assert chart.heading.key == "committeeLoad.full"
    assert chart.heading.params == {"full": 1, "sessions": 1}


def test_session_one_below_capacity_has_room():
    chart = committee_load_from(result([session_load("commission", 7, 5, 4)]), ORSettings())
    assert chart.optimised[0].full is False
    assert chart.full_sessions == 0
    assert chart.heading.key == "committeeLoad.room"
    assert chart.heading.params == {"sessions": 1}


def test_zero_capacity_session_is_full():
    chart = committee_load_from(result([session_load("board", 7, 0, 0)]), ORSettings())
    assert chart.optimised[0].full is True


def test_capacity_steps_follow_each_session():
    chart = committee_load_from(
        result([session_load("commission", 7, 5, 2), session_load("commission", 21, 3, 1)]), ORSettings())
    assert [point.capacity for point in chart.optimised] == [5, 3]
    assert [point.used for point in chart.optimised] == [2, 1]


def test_full_sessions_counts_optimised_only():
    chart = committee_load_from(
        result([session_load("commission", 7, 5, 5)], [session_load("commission", 7, 5, 5)]), ORSettings())
    assert chart.full_sessions == 1
    assert len(chart.current_practice) == 1


def test_current_practice_series_kept():
    chart = committee_load_from(
        result([session_load("commission", 7, 5, 1)], [session_load("commission", 7, 5, 4), session_load("board", 7, 10, 1)]),
        ORSettings())
    assert [(p.kind, p.used) for p in chart.current_practice] == [("board", 1), ("commission", 4)]


def test_restricted_reader_never_runs_the_solver(monkeypatch):
    def refuse(request):
        raise AssertionError("a restricted reader must not run the solver")
    monkeypatch.setattr(proc_or, "schedule", refuse)
    assert load_committee(False, AS_OF) == (None, "restricted")


def test_solver_failure_is_unavailable_not_500(monkeypatch):
    def down(request):
        raise RuntimeError("solver down")
    monkeypatch.setattr(proc_or, "schedule", down)
    assert load_committee(True, AS_OF) == (None, "unavailable")


def test_assumption_names_interval_and_capacity():
    settings = ORSettings(commission_every_days=14, commission_capacity=5, board_every_days=28,
                          board_capacity=10)
    chart = committee_load_from(result([]), settings)
    for number in ("14", "5", "28", "10"):
        assert number in chart.assumption
    assert chart.heading.key == "committeeLoad.empty"


def test_or_settings_is_passed_to_the_solver(monkeypatch):
    from modules.insights import dashboard_phase2
    seen = {}
    settings = ORSettings(solver_time_limit_s=0.1)

    def schedule(request):
        seen["settings"] = request.settings
        return result([session_load("commission", 7, 5, 1)])
    monkeypatch.setattr(proc_or, "schedule", schedule)
    monkeypatch.setattr(dashboard_phase2, "OR_SETTINGS", settings)
    chart, status = load_committee(True, AS_OF)
    assert status == "computed" and chart is not None
    assert seen["settings"].solver_time_limit_s == 0.1


@pytest.mark.parametrize("status", ["INFEASIBLE", "UNKNOWN", "MODEL_INVALID", "SOMETHING_ELSE"])
def test_unsolved_status_is_unavailable_not_zero(monkeypatch, status):
    zero_load = result([session_load("commission", 7, 5, 0)], status=status)
    monkeypatch.setattr(proc_or, "schedule", lambda request: zero_load)
    assert load_committee(True, AS_OF) == (None, "unavailable")


def test_feasible_status_is_computed(monkeypatch):
    feasible = result([session_load("commission", 7, 5, 1)], status="FEASIBLE")
    monkeypatch.setattr(proc_or, "schedule", lambda request: feasible)
    chart, status = load_committee(True, AS_OF)
    assert status == "computed" and chart is not None


def test_unsolved_status_reaches_phase_two_as_unavailable(monkeypatch):
    unsolved = result([session_load("commission", 7, 5, 0)], status="INFEASIBLE")
    monkeypatch.setattr(proc_or, "schedule", lambda request: unsolved)
    charts = rassed_phase_two(DashboardFilters(), True, AS_OF)
    assert charts.committee_load is None
    assert charts.committee_load_status == "unavailable"


def test_phase_two_passes_its_day_to_the_schedule(monkeypatch):
    seen = {}

    def schedule(request):
        seen["as_of"] = request.as_of
        return result([session_load("commission", 7, 5, 1)])
    monkeypatch.setattr(proc_or, "schedule", schedule)
    rassed_phase_two(DashboardFilters(), True, AS_OF)
    assert seen["as_of"] == AS_OF
