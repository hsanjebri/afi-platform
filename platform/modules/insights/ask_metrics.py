"""The computations behind "ask the data": one pure function per metric, every number from code."""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from modules.insights import geo
from modules.insights.contract import AskFilters, DashboardFilters, ForecastRange, ZoneRef
from modules.insights.dashboard_context import TIMELINE_STATUSES, is_dated, is_expired, select_lots
from modules.proc_contracts.contract import TenderLot
from modules.proc_or import contract as proc_or
from modules.proc_or.contract import ORSettings

NEAR_DAYS = 45


def _zone_matches(lot: TenderLot, ref: ZoneRef) -> bool:
    if lot.zone != ref.zone:
        return False
    code = geo.resolve_governorate(lot.governorate)
    if ref.governorate is not None:
        return code == ref.governorate.code
    return code is None and (lot.governorate or None) == ref.governorate_text


def select(lots: list[TenderLot], filters: AskFilters) -> list[TenderLot]:
    """Procedure and period through the dashboard selection, then governorate, zone and step."""
    selected, _ = select_lots(lots, DashboardFilters(start=filters.start, end=filters.end,
                                                     procedure=filters.procedure))
    if filters.governorate is not None:
        code = filters.governorate.code
        selected = [x for x in selected if geo.resolve_governorate(x.governorate) == code]
    if filters.zone is not None:
        selected = [x for x in selected if _zone_matches(x, filters.zone)]
    if filters.step is not None:
        selected = [x for x in selected if x.status == filters.step]
    return selected


def late_tenders(lots: list[TenderLot], as_of: date) -> tuple[int, int]:
    """(distinct tenders, lots) launched, unsigned, with the offer expired: as_of after J120."""
    late = [x for x in lots if x.status in TIMELINE_STATUSES and is_dated(x) and is_expired(x, as_of)]
    return len({x.n for x in late}), len(late)


def open_tenders(lots: list[TenderLot], as_of: date) -> tuple[int, int]:
    """(distinct tenders, lots) launched and neither signed nor unsuccessful."""
    open_ = [x for x in lots if x.status in TIMELINE_STATUSES]
    return len({x.n for x in open_}), len(open_)


def near_j120_lots(lots: list[TenderLot], as_of: date) -> tuple[int, int]:
    """(lots, lots) whose offer validity ends within 45 days: J120 minus 45 reached, J120 not passed."""
    near = [x for x in lots if x.status in TIMELINE_STATUSES and not is_expired(x, as_of)
            and x.j120_minus_45 is not None and as_of >= x.j120_minus_45.date()]
    return len(near), len(near)


def avg_evaluation_days(lots: list[TenderLot], as_of: date) -> tuple[float | None, int]:
    """(mean days from sending to evaluation to its report, cases), half-up to 0.1; None without a case."""
    days = []
    for x in lots:
        if x.sent_for_evaluation is None or x.evaluation_report is None or x.evaluation_report.date() > as_of:
            continue
        gap = (x.evaluation_report - x.sent_for_evaluation).days
        if gap >= 0:
            days.append(gap)
    if not days:
        return None, 0
    mean = (Decimal(sum(days)) / Decimal(len(days))).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return float(mean), len(days)


def forecast_metric(selected: list[TenderLot], all_lots: list[TenderLot], as_of: date,
                    settings: ORSettings | None = None) -> ForecastRange:
    """The open lots of the selection as one group: when the last of them is signed."""
    ids = list(dict.fromkeys(x.id for x in selected if x.status in TIMELINE_STATUSES))
    result = proc_or.completion_forecast({"all": ids}, all_lots, as_of, settings or ORSettings())
    group = result.groups[0]
    return ForecastRange(
        lots=group.lots, forecast_lots=group.forecast_lots, not_forecast=dict(group.not_forecast),
        p10=group.p10, p50=group.p50, p90=group.p90, simulated=group.simulated, label=group.label,
        thin_steps=list(group.thin_steps))
