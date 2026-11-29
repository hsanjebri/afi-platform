from typing import get_args

from modules.insights import contract
from modules.insights.contract import *  # noqa: F403

PLAN_HEADING_KEYS = {
    "timeline.empty", "timeline.onlyUndated", "timeline.expired", "timeline.atRisk", "timeline.allWithin",
    "timeline.noneExpired", "signed.empty", "signed.noTrackedLots", "signed.noSignatureDates",
    "signed.progress", "durations.empty", "durations.allThin", "durations.slowest", "planGap.empty",
    "planGap.late", "planGap.noneLate", "watchlist.empty", "watchlist.onlyUndated", "watchlist.count",
}
PHASE_TWO_HEADING_KEYS = {
    "committeeLoad.empty", "committeeLoad.full", "committeeLoad.room", "penalties.empty", "penalties.capped",
    "penalties.uncapped", "budget.empty", "budget.progress", "zones.empty", "zones.progress",
}


def test_health_reports_built_module():
    h = contract.health()
    assert h.module == "insights" and h.status == "ok" and h.db_schema == "insights"
    assert contract.PLANNED == []
    assert h.details["planned"] == []


def test_heading_keys_are_exactly_the_twenty_nine():
    keys = get_args(contract.HeadingKey)
    assert len(keys) == 29 and len(set(keys)) == 29
    assert set(keys) == PLAN_HEADING_KEYS | PHASE_TWO_HEADING_KEYS


def test_risk_readers_hold_exactly_the_three_planning_roles():
    assert contract.RISK_READERS == frozenset(
        {"procurement_officer", "committee_secretariat", "director_general"})


def test_dashboard_functions_are_callable():
    for fn in ("rassed_dashboard", "portfolio_status", "offer_timeline", "expiry_watchlist",
               "signed_plan_vs_reality", "bottlenecks", "plan_vs_reality"):
        assert callable(getattr(contract, fn))


def test_rassed_phase_two_is_exposed():
    import inspect
    signature = inspect.signature(contract.rassed_phase_two)
    assert list(signature.parameters) == ["filters", "include_risk", "as_of"]
    assert signature.parameters["as_of"].default is None
    assert signature.return_annotation == "PhaseTwoCharts" or signature.return_annotation is contract.PhaseTwoCharts


def test_stub_models_are_gone():
    for name in ("WatchlistItem", "PortfolioStatus", "StepBottleneck", "PlanGap"):
        assert not hasattr(contract, name)


def test_single_chart_functions_match_the_aggregate(monkeypatch):
    from modules.insights.contract import DashboardFilters
    from modules.insights.tests.dashboard_helpers import AS_OF, lot, plan_item, risk, run_info
    from modules.insights.tests.test_dashboard_context import fake_sources
    from modules.proc_contracts import contract as contracts
    from modules.proc_or import contract as proc_or

    lots = [
        lot(1, "opened", opening=-10, zone="North"),
        lot(2, "under_evaluation", opening=-40, sent_for_evaluation=-12, zone="North"),
        lot(3, "opened", opening=-130, zone="South"),
        lot(4, "signed", opening=-100, signature_date=-20, zone="North"),
        lot(5, "opened"),
    ]
    fake_sources(monkeypatch, lots, {})
    monkeypatch.setattr(contracts, "list_plan", lambda: [plan_item(1, publish="2026-09", signature_date="2026-11")])
    by_id = {x.id: x for x in lots}

    def risks_and_steps(lot_ids, settings=None, lots=None, as_of=None):
        return proc_or.LotRiskStepBatch(
            lots=[proc_or.LotRiskStep(lot_id=i, risk=risk(by_id[i], 20, 40, 150), critical_path=None)
                  for i in lot_ids], failed=[], run_info=run_info())

    monkeypatch.setattr(proc_or, "lot_risks_and_steps", risks_and_steps)
    filters = DashboardFilters()

    full = contract.rassed_dashboard(filters, include_risk=True)
    assert full.as_of == AS_OF
    assert full.timeline.rows and any(r.risk is not None for r in full.timeline.rows)
    assert contract.portfolio_status(filters, include_risk=True) == full.summary
    assert contract.offer_timeline(filters, include_risk=True) == full.timeline
    assert contract.expiry_watchlist(filters, include_risk=True) == full.watchlist
    assert contract.signed_plan_vs_reality(filters) == full.signed
    assert contract.bottlenecks(filters) == full.durations
    assert contract.plan_vs_reality(filters) == full.plan_gaps

    restricted = contract.offer_timeline(filters, include_risk=False)
    assert restricted == contract.rassed_dashboard(filters, include_risk=False).timeline
    assert restricted.rows
    assert all(r.risk is None and r.risk_display is None and r.band is None for r in restricted.rows)


def test_dalila_phase_two_is_exposed():
    assert callable(contract.dalila_phase_two)
    assert set(contract.DalilaPhaseTwoPayload.model_fields) == {
        "day_from", "day_to", "min_sessions", "journey", "language", "channel", "incentives"}
