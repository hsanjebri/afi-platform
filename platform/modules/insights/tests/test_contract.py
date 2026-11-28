from typing import get_args

from modules.insights import contract
from modules.insights.contract import *  # noqa: F403

PLAN_HEADING_KEYS = {
    "timeline.empty", "timeline.onlyUndated", "timeline.expired", "timeline.atRisk", "timeline.allWithin",
    "timeline.noneExpired", "signed.empty", "signed.noTrackedLots", "signed.noSignatureDates",
    "signed.progress", "durations.empty", "durations.allThin", "durations.slowest", "planGap.empty",
    "planGap.late", "planGap.noneLate", "watchlist.empty", "watchlist.onlyUndated", "watchlist.count",
}


def test_health_reports_built_module():
    h = contract.health()
    assert h.module == "insights" and h.status == "ok" and h.db_schema == "insights"
    assert contract.PLANNED == []
    assert h.details["planned"] == []


def test_heading_keys_are_exactly_the_nineteen():
    keys = get_args(contract.HeadingKey)
    assert len(keys) == 19 and len(set(keys)) == 19
    assert set(keys) == PLAN_HEADING_KEYS


def test_risk_readers_hold_exactly_the_three_planning_roles():
    assert contract.RISK_READERS == frozenset(
        {"procurement_officer", "committee_secretariat", "director_general"})


def test_dashboard_functions_are_callable():
    for fn in ("rassed_dashboard", "portfolio_status", "offer_timeline", "expiry_watchlist",
               "signed_plan_vs_reality", "bottlenecks", "plan_vs_reality"):
        assert callable(getattr(contract, fn))


def test_stub_models_are_gone():
    for name in ("WatchlistItem", "PortfolioStatus", "StepBottleneck", "PlanGap"):
        assert not hasattr(contract, name)
