"""Rassed zone forecast: per (governorate, zone), the range of dates by which its open lots are signed.

Lots are grouped like the zone progress map. The ranges come from proc_or's Monte Carlo; nothing is
computed here, and a reader outside the risk readers gets an empty payload without any simulation."""
from __future__ import annotations

from datetime import date

from kernel.config import get_settings
from modules.insights.contract import (
    UNSET, AppliedFilters, DashboardFilters, ForecastRange, ZoneForecast, ZoneForecasts,
)
from modules.insights.dashboard_context import TIMELINE_STATUSES, select_lots, validate_filters
from modules.proc_contracts import contract as contracts
from modules.proc_contracts.contract import TenderLot
from modules.proc_or import contract as proc_or
from modules.proc_or.contract import GroupForecast, ORSettings

OR_SETTINGS: ORSettings | None = None   # tests lower n_runs, as the phase 2 builders do

SEPARATOR = "\x1f"


def _key(governorate: str | None, zone: str) -> str:
    return f"{governorate or ''}{SEPARATOR}{zone}"


def _range(group: GroupForecast) -> ForecastRange:
    return ForecastRange(
        lots=group.lots, forecast_lots=group.forecast_lots, not_forecast=dict(group.not_forecast),
        p10=group.p10, p50=group.p50, p90=group.p90, simulated=group.simulated, label=group.label,
        thin_steps=list(group.thin_steps))


def rassed_forecast(filters: DashboardFilters, include_risk: bool, as_of: date | None = None,
                    settings: ORSettings | None = None, lots: list[TenderLot] | None = None) -> ZoneForecasts:
    validate_filters(filters)
    day = as_of or get_settings().today()
    all_lots = contracts.list_tenders() if lots is None else lots
    selected, undated_excluded = select_lots(all_lots, filters)
    applied = AppliedFilters(**filters.model_dump(), lots_total=len(all_lots), lots_selected=len(selected),
                             undated_excluded=undated_excluded)
    if not include_risk:
        return ZoneForecasts(as_of=day, risk_access="restricted", zones=[], applied=applied, n_runs=None,
                             seed=None, thin_threshold=None)
    zones: dict[tuple[str | None, str], list[TenderLot]] = {}
    for lot in selected:
        zones.setdefault((lot.governorate, lot.zone or UNSET), []).append(lot)
    order = sorted(zones, key=lambda k: (k[0] or "", k[1]))
    groups = {_key(*k): list(dict.fromkeys(x.id for x in zones[k] if x.status in TIMELINE_STATUSES))
              for k in order}
    result = proc_or.completion_forecast(groups, all_lots, day, settings or OR_SETTINGS or ORSettings())
    by_key = {g.key: g for g in result.groups}
    entries = []
    for k in order:
        group = by_key[_key(*k)]
        entries.append(ZoneForecast(governorate=k[0], zone=k[1], lots=len(zones[k]), open_lots=group.lots,
                                    forecast=_range(group)))
    return ZoneForecasts(as_of=result.as_of, risk_access="full", zones=entries, applied=applied,
                         n_runs=result.n_runs, seed=result.seed, thin_threshold=result.thin_threshold)
