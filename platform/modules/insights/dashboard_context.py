"""Rassed dashboard: filters, lot selection and the one-shot loader every builder reads from."""
import re
from dataclasses import dataclass, field
from datetime import date

from kernel.config import get_settings
from modules.insights.contract import UNSET, DashboardFilters, FilterOption, FilterOptions
from modules.proc_contracts import contract as contracts
from modules.proc_contracts.contract import Alert, PlanItem, PlanMatchReport, TenderLot
from modules.proc_or import contract as proc_or
from modules.proc_or.contract import LotRisk, ORSettings, RunInfo

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
MAX_SPAN_MONTHS = 36
MAX_VALUE_LENGTH = 100
# Statuses that belong on the offer-validity timeline: the offer is out and not yet signed.
TIMELINE_STATUSES = frozenset({
    "published", "opened", "under_evaluation", "evaluated", "at_commission", "approved_waiting_signature",
})


@dataclass(frozen=True)
class DashboardContext:
    as_of: date
    filters: DashboardFilters
    include_risk: bool
    all_lots: list[TenderLot]
    lots: list[TenderLot]                       # selected by the filters
    undated_excluded: int
    plan: list[PlanItem]
    matches: PlanMatchReport
    alerts: list[Alert]
    risks: dict[str, LotRisk] = field(default_factory=dict)
    risk_failures: dict[str, str] = field(default_factory=dict)
    blocking_steps: dict[str, str | None] = field(default_factory=dict)
    run_info: RunInfo | None = None
    settings: ORSettings = field(default_factory=ORSettings)


def parse_month(value: str) -> tuple[int, int]:
    """(year, month) of a YYYY-MM string."""
    if not MONTH_RE.match(value):
        raise ValueError(f"Mois invalide : « {value[:MAX_VALUE_LENGTH]} » (format AAAA-MM attendu).")
    return int(value[:4]), int(value[5:7])


def _month_index(ym: tuple[int, int]) -> int:
    return ym[0] * 12 + ym[1] - 1


def validate_filters(filters: DashboardFilters) -> None:
    """Raise ValueError (French message) when a filter is malformed; unknown values are not errors."""
    for name in ("start", "end", "zone", "procedure", "directorate"):
        value = getattr(filters, name)
        if value is not None and len(value) > MAX_VALUE_LENGTH:
            raise ValueError(f"Filtre « {name} » trop long (au plus {MAX_VALUE_LENGTH} caractères).")
    start = parse_month(filters.start) if filters.start is not None else None
    end = parse_month(filters.end) if filters.end is not None else None
    if start and end:
        if _month_index(start) > _month_index(end):
            raise ValueError("La période est inversée : le début doit précéder la fin.")
        if _month_index(end) - _month_index(start) + 1 > MAX_SPAN_MONTHS:
            raise ValueError(f"La période dépasse {MAX_SPAN_MONTHS} mois.")


def launch_month(lot: TenderLot) -> tuple[int, int] | None:
    """Month the lot was launched: TUNEPS insertion, else opening, else plan month."""
    for d in (lot.tuneps_insertion, lot.opening, lot.plan_month):
        if d is not None:
            return d.year, d.month
    return None


def is_dated(lot: TenderLot) -> bool:
    return lot.opening is not None and lot.j120 is not None


def is_expired(lot: TenderLot, as_of: date) -> bool:
    """Expired only after J120; on the J120 day the offer is still valid."""
    return lot.j120 is not None and as_of > lot.j120.date()


def eligible_for_risk(lot: TenderLot, as_of: date) -> bool:
    return lot.status in TIMELINE_STATUSES and is_dated(lot) and not is_expired(lot, as_of)


def _field_matches(wanted: str | None, actual: str | None) -> bool:
    if wanted is None:
        return True
    if wanted == UNSET:
        return not actual
    return actual == wanted


def select_lots(lots: list[TenderLot], filters: DashboardFilters) -> tuple[list[TenderLot], int]:
    """The lots that pass every filter, and how many were left out only because they have no launch date."""
    start = parse_month(filters.start) if filters.start is not None else None
    end = parse_month(filters.end) if filters.end is not None else None
    selected: list[TenderLot] = []
    undated_excluded = 0
    for lot in lots:
        if not (_field_matches(filters.zone, lot.zone) and _field_matches(filters.procedure, lot.nature)
                and _field_matches(filters.directorate, lot.directorate)):
            continue
        if start or end:
            month = launch_month(lot)
            if month is None:
                undated_excluded += 1
                continue
            if (start and month < start) or (end and month > end):
                continue
        selected.append(lot)
    return selected, undated_excluded


def _options(values: list[str | None]) -> list[FilterOption]:
    counts: dict[str, int] = {}
    unset = 0
    for v in values:
        if v:
            counts[v] = counts.get(v, 0) + 1
        else:
            unset += 1
    out = [FilterOption(value=v, count=counts[v]) for v in sorted(counts)]
    if unset:
        out.append(FilterOption(value=UNSET, count=unset))
    return out


def filter_options(lots: list[TenderLot]) -> FilterOptions:
    """Values to pick from, counted over every lot (before filtering); "unset" last."""
    return FilterOptions(
        zones=_options([lot.zone for lot in lots]),
        procedures=_options([lot.nature for lot in lots]),
        directorates=_options([lot.directorate for lot in lots]),
    )


def load_context(filters: DashboardFilters, include_risk: bool, as_of: date | None = None) -> DashboardContext:
    """Read every source once; simulate (dated and open lots only, in bounded chunks: risk and blocking step) when the reader may see risk."""
    validate_filters(filters)
    as_of = as_of or get_settings().today()
    all_lots = contracts.list_tenders()
    lots, undated_excluded = select_lots(all_lots, filters)
    plan = contracts.list_plan()
    matches = contracts.match_plan()
    selected_ids = {lot.id for lot in lots}
    alerts = [a for a in contracts.list_alerts(as_of=as_of) if a.lot_id in selected_ids]
    settings = ORSettings()
    risks: dict[str, LotRisk] = {}
    failures: dict[str, str] = {}
    run_info: RunInfo | None = None
    steps: dict[str, str | None] = {}
    if include_risk:
        ids = list(dict.fromkeys(lot.id for lot in lots if eligible_for_risk(lot, as_of)))
        size = proc_or.MAX_LOTS_PER_CALL
        for start in range(0, max(len(ids), 1), size):
            batch = proc_or.lot_risks_and_steps(ids[start:start + size], settings, lots=all_lots, as_of=as_of)
            for entry in batch.lots:
                risks[entry.lot_id] = entry.risk
                steps[entry.lot_id] = proc_or.blocking_step_of(entry)
            for failed in batch.failed:
                failures[failed.lot_id] = failed.error
            if run_info is None:
                run_info = batch.run_info
    return DashboardContext(
        as_of=as_of, filters=filters, include_risk=include_risk, all_lots=all_lots, lots=lots,
        undated_excluded=undated_excluded, plan=plan, matches=matches, alerts=alerts, risks=risks,
        risk_failures=failures, blocking_steps=steps, run_info=run_info, settings=settings)
