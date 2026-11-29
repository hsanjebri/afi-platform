"""Rassed phase 2 charts (#77): committee load, penalty exposure, committed vs paid, zone progress.

The builders are pure: they receive contracts, lots, penalty lines and an `as_of` date, and return the
payload. Only the loader reads the other modules' contracts. Figures come from code; the 5 % cap is never
recomputed here, it is copied from `proc_execution.PenaltyLine.cap`.
"""
from __future__ import annotations

import logging
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from kernel.config import get_settings
from modules.insights.contract import (
    UNSET, AppliedFilters, BudgetPoint, BudgetSeries, CommitteeLoad, CommitteeLoadPoint, DashboardFilters,
    GovernorateProgress, Heading, PenaltyBar, PenaltyExposureChart, PhaseTwoCharts, ZoneMap, ZoneProgress,
)
from modules.insights.dashboard_context import is_expired, select_lots, validate_filters
from modules.proc_contracts.contract import TenderLot
from modules.proc_execution.contract import ExecutionContract, Exposure, PenaltyLine
from modules.proc_or.contract import ORSettings, ScheduleRequest, ScheduleResult, SessionLoad

log = logging.getLogger(__name__)

OR_SETTINGS: ORSettings | None = None   # passed to the scheduler; tests lower the solver time limit

COMMISSION = "commission"
BOARD = "board"


def _month(day: date) -> tuple[int, int]:
    return day.year, day.month


def _month_label(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def _next_month(month: tuple[int, int]) -> tuple[int, int]:
    year, number = month
    return (year + 1, 1) if number == 12 else (year, number + 1)


def _points(load: list[SessionLoad]) -> list[CommitteeLoadPoint]:
    out = [CommitteeLoadPoint(kind=item.kind, date=item.date, used=item.used, capacity=item.capacity,
                              full=item.used >= item.capacity) for item in load]
    return sorted(out, key=lambda point: (point.date, point.kind))


def _assumption(settings: ORSettings) -> str:
    return (f"calendrier supposé : une séance de commission tous les {settings.commission_every_days} jours "
            f"(capacité {settings.commission_capacity} dossiers) ; une séance du conseil d'administration tous "
            f"les {settings.board_every_days} jours (capacité {settings.board_capacity} dossiers)")


def committee_load_from(result: ScheduleResult, settings: ORSettings) -> CommitteeLoad:
    """Per-session occupancy from one solve; the capacity line steps with each session."""
    optimised = _points(result.session_load)
    comparison = _points(result.current_practice.session_load) if result.current_practice else []
    full = sum(1 for point in optimised if point.full)
    if optimised:
        heading = (Heading(key="committeeLoad.full", params={"full": full, "sessions": len(optimised)})
                   if full else Heading(key="committeeLoad.room", params={"sessions": len(optimised)}))
    else:
        heading = Heading(key="committeeLoad.empty")
    return CommitteeLoad(optimised=optimised, current_practice=comparison, full_sessions=full,
                         assumption=_assumption(settings), heading=heading)


def load_committee(include_risk: bool, as_of: date) -> tuple[CommitteeLoad | None, str]:
    """The committee chart, or None with its status. A restricted reader never runs the solver."""
    if not include_risk:
        return None, "restricted"
    from modules.proc_or import contract as proc_or
    settings = OR_SETTINGS or ORSettings()
    try:
        result = proc_or.schedule(ScheduleRequest(settings=settings, as_of=as_of))
    except Exception as exc:  # class name only: messages can carry solver internals
        log.warning("committee load not computed: %s", type(exc).__name__)
        return None, "unavailable"
    if result.solver_status not in proc_or.SOLVED_STATUSES:
        log.warning("committee load not computed: solver status %s", result.solver_status)
        return None, "unavailable"
    return committee_load_from(result, settings), "computed"


def _pct(part: Decimal, whole: Decimal) -> Decimal:
    return (part * 100 / whole).quantize(Decimal("0.01"), ROUND_HALF_UP)


def penalties_from(lines: list[PenaltyLine], exposure: Exposure) -> PenaltyExposureChart:
    """One bar per contract, in the order of `penalty_lines`; counts copied from `exposure`.

    A contract whose value is not above zero has no share: it gets no bar and is counted apart."""
    bars: list[PenaltyBar] = []
    not_computable = 0
    for line in lines:
        value = line.contract.amount_excl_vat
        if value <= 0:
            not_computable += 1
            continue
        bars.append(PenaltyBar(ref=line.contract.ref, state=line.state, days_late=line.days_late,
                               penalty=line.penalty, uncapped=line.uncapped, cap=line.cap,
                               penalty_pct=_pct(line.penalty, value), uncapped_pct=_pct(line.uncapped, value),
                               cap_pct=_pct(line.cap, value), capped=line.capped, flags=list(line.flags)))
    if exposure.contracts == 0:
        heading = Heading(key="penalties.empty")
    elif exposure.capped_contracts:
        heading = Heading(key="penalties.capped", params={"capped": exposure.capped_contracts,
                                                          "contracts": exposure.contracts})
    else:
        heading = Heading(key="penalties.uncapped", params={"contracts": exposure.contracts})
    return PenaltyExposureChart(as_of=exposure.as_of, bars=bars, total=exposure.total,
                                contracts=exposure.contracts, late_contracts=exposure.late_contracts,
                                capped_contracts=exposure.capped_contracts, not_computable=not_computable,
                                heading=heading)


def budget_from(contracts: list[ExecutionContract], as_of: date) -> BudgetSeries:
    """Cumulative committed (at the service order month) and paid (at each payment month), up to `as_of`."""
    committed: dict[tuple[int, int], Decimal] = {}
    paid: dict[tuple[int, int], Decimal] = {}
    committed_total = Decimal("0")
    undated = 0
    for contract in contracts:
        if contract.start is None:
            undated += 1
        elif contract.start <= as_of:
            key = _month(contract.start)
            committed[key] = committed.get(key, Decimal("0")) + contract.amount_excl_vat
            committed_total += contract.amount_excl_vat
        for payment in contract.payments:
            if payment.paid_on <= as_of:
                key = _month(payment.paid_on)
                paid[key] = paid.get(key, Decimal("0")) + payment.amount_excl_vat
    paid_total = sum((contract.paid(as_of) for contract in contracts), Decimal("0"))
    events = sorted(set(committed) | set(paid))
    points: list[BudgetPoint] = []
    if events:
        month = events[0]
        end = _month(as_of)
        committed_cum = Decimal("0")
        paid_cum = Decimal("0")
        while month <= end:
            committed_cum += committed.get(month, Decimal("0"))
            paid_cum += paid.get(month, Decimal("0"))
            points.append(BudgetPoint(month=_month_label(*month), committed_cum=committed_cum,
                                      paid_cum=paid_cum))
            month = _next_month(month)
    if committed_total == 0:
        heading = Heading(key="budget.empty")
    else:
        pct = int(paid_total * 100 / committed_total)   # Decimal, then truncation towards zero: floor here
        heading = Heading(key="budget.progress", params={"paid_pct": pct})
    return BudgetSeries(as_of=as_of, points=points, committed_total=committed_total, paid_total=paid_total,
                        undated=undated, heading=heading)


class _Bucket:
    __slots__ = ("lots", "signed", "open", "expired", "unsuccessful", "validated", "proposed")

    def __init__(self) -> None:
        self.lots = self.signed = self.open = self.expired = self.unsuccessful = 0
        self.validated = self.proposed = 0

    def add(self, lot: TenderLot, as_of: date) -> None:
        self.lots += 1
        if lot.status == "signed":
            self.signed += 1
        elif lot.status == "unsuccessful":
            self.unsuccessful += 1
        elif is_expired(lot, as_of):
            self.expired += 1
        else:
            self.open += 1
        if lot.location_status == "validated":
            self.validated += 1
        elif lot.location_status == "proposed":
            self.proposed += 1

    def progress(self, zone: str) -> ZoneProgress:
        return ZoneProgress(zone=zone, lots=self.lots, signed=self.signed, open=self.open,
                            expired=self.expired, unsuccessful=self.unsuccessful,
                            validated=self.validated, proposed=self.proposed)


def zones_from(lots: list[TenderLot], filters: DashboardFilters, as_of: date) -> ZoneMap:
    """Lot status per governorate and zone; a lot with no location at all is counted, never guessed."""
    selected, undated_excluded = select_lots(lots, filters)
    groups: dict[tuple[str | None, str], _Bucket] = {}
    unlocated = 0
    for lot in selected:
        if lot.zone is None and lot.governorate is None:
            unlocated += 1
            continue
        key = (lot.governorate, lot.zone or UNSET)
        groups.setdefault(key, _Bucket()).add(lot, as_of)
    by_governorate: dict[str | None, dict[str, _Bucket]] = {}
    for (governorate, zone), bucket in groups.items():
        by_governorate.setdefault(governorate, {})[zone] = bucket
    governorates: list[GovernorateProgress] = []
    for governorate, zones in by_governorate.items():
        entries = sorted((bucket.progress(zone) for zone, bucket in zones.items()),
                         key=lambda entry: (-entry.lots, entry.zone))
        total = _Bucket()
        for entry in entries:
            total.lots += entry.lots
            total.signed += entry.signed
            total.open += entry.open
            total.expired += entry.expired
            total.unsuccessful += entry.unsuccessful
            total.validated += entry.validated
            total.proposed += entry.proposed
        governorates.append(GovernorateProgress(
            governorate=governorate, lots=total.lots, signed=total.signed, open=total.open,
            expired=total.expired, unsuccessful=total.unsuccessful, validated=total.validated,
            proposed=total.proposed, zones=entries))
    governorates.sort(key=lambda entry: (-entry.lots, entry.governorate is None, entry.governorate or ""))
    if not selected:
        heading = Heading(key="zones.empty")
    else:
        zones_total = sum(len(entry.zones) for entry in governorates)
        signed_total = sum(entry.signed for entry in governorates)
        heading = Heading(key="zones.progress", params={"zones": zones_total, "signed": signed_total,
                                                        "lots": len(selected)})
    applied = AppliedFilters(**filters.model_dump(), lots_total=len(lots), lots_selected=len(selected),
                             undated_excluded=undated_excluded)
    return ZoneMap(as_of=as_of, governorates=governorates, unlocated=unlocated,
                   validated=sum(entry.validated for entry in governorates),
                   proposed=sum(entry.proposed for entry in governorates), applied=applied, heading=heading)


def rassed_phase_two(filters: DashboardFilters, include_risk: bool,
                     as_of: date | None = None) -> PhaseTwoCharts:
    from modules.proc_contracts import contract as contracts
    from modules.proc_execution import contract as execution

    validate_filters(filters)
    day = as_of or get_settings().today()
    lines = execution.penalty_lines(day)
    exposure = execution.exposure(day)
    shelves = execution.list_contracts()
    committee, status = load_committee(include_risk, day)
    return PhaseTwoCharts(
        as_of=day,
        committee_load=committee,
        committee_load_status=status,
        penalties=penalties_from(lines, exposure),
        budget=budget_from(shelves, day),
        zones=zones_from(contracts.list_tenders(), filters, day),
    )
