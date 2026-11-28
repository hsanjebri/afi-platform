"""Rassed dashboard aggregate: one load of the portfolio, six builders, one response."""
from modules.insights.contract import (
    AppliedFilters, DashboardFilters, RassedDashboard, SimulationSnapshot,
)


def rassed_dashboard(filters: DashboardFilters, include_risk: bool) -> RassedDashboard:
    from modules.insights import dashboard_context, dashboard_plan, dashboard_timeline
    ctx = dashboard_context.load_context(filters, include_risk=include_risk)
    simulation = None
    if include_risk:
        simulation = SimulationSnapshot(
            as_of=ctx.as_of, seed=ctx.settings.seed, n_runs=ctx.settings.n_runs,
            thin_steps=list(ctx.run_info.thin_steps) if ctx.run_info else [], lots_simulated=len(ctx.risks))
    return RassedDashboard(
        as_of=ctx.as_of,
        risk_access="full" if include_risk else "restricted",
        filters=AppliedFilters(
            **filters.model_dump(), lots_total=len(ctx.all_lots), lots_selected=len(ctx.lots),
            undated_excluded=ctx.undated_excluded),
        options=dashboard_context.filter_options(ctx.all_lots),
        summary=dashboard_timeline.build_summary(ctx),
        timeline=dashboard_timeline.build_timeline(ctx),
        signed=dashboard_plan.build_signed(ctx),
        durations=dashboard_plan.build_durations(ctx),
        plan_gaps=dashboard_plan.build_plan_gaps(ctx),
        watchlist=dashboard_timeline.build_watchlist(ctx),
        simulation=simulation,
    )
