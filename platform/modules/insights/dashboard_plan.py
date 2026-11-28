"""Rassed dashboard builders: signed tenders against the plan, step durations, plan gaps."""
from datetime import datetime

import numpy as np

from modules.insights.contract import (
    DurationAnomaly, Heading, MonthPoint, PlanGapRow, PlanGaps, PlanGapStep, PlanGapStepKey, SignedSeries,
    StepDuration, StepDurations,
)
from modules.insights.dashboard_context import DashboardContext, parse_month
from modules.proc_contracts.contract import PlanItem, TenderLot
from modules.proc_or import contract as proc_or

LINKED_STEPS: tuple[PlanGapStepKey, ...] = ("open_offers", "purchasing_commission", "send_to_markets_commission")


def _label(ym: tuple[int, int]) -> str:
    return f"{ym[0]:04d}-{ym[1]:02d}"


def _index(ym: tuple[int, int]) -> int:
    return ym[0] * 12 + ym[1] - 1


def _ym(d: datetime | None) -> tuple[int, int] | None:
    return (d.year, d.month) if d is not None else None


def _plan_month(planned: dict[str, str | None], step: str) -> tuple[int, int] | None:
    """The planned month of a step; absent, null or malformed all read as no planned month."""
    value = planned.get(step)
    if not value:
        return None
    try:
        return parse_month(value)
    except ValueError:
        return None


def _axis(ctx: DashboardContext) -> list[tuple[int, int]]:
    if ctx.filters.start is not None and ctx.filters.end is not None:
        first, last = _index(parse_month(ctx.filters.start)), _index(parse_month(ctx.filters.end))
        return [(i // 12, i % 12 + 1) for i in range(first, last + 1)]
    return [(ctx.as_of.year, m) for m in range(1, 13)]


def _earliest(lots: list[TenderLot], field: str) -> datetime | None:
    values = [getattr(lot, field) for lot in lots if getattr(lot, field) is not None]
    return min(values) if values else None


def _by_tender(lots: list[TenderLot]) -> dict[int, list[TenderLot]]:
    out: dict[int, list[TenderLot]] = {}
    for lot in lots:
        out.setdefault(lot.n, []).append(lot)
    return out


# ---- signed -----------------------------------------------------------------------------------

def _confirmed_links(ctx: DashboardContext) -> dict[int, int]:
    """Tender number -> plan line number, confirmed links only (a confirmed entry without plan_n is unlinked)."""
    links: dict[int, int] = {}
    for m in ctx.matches.tenders:
        if m.status == "confirmed" and m.plan_n is not None:
            links.setdefault(m.n, m.plan_n)
    return links


def _counts_in_period(ctx: DashboardContext, line: PlanItem) -> bool | None:
    """True/False for a plan line against the period; None when the period is set and the line has no publish month."""
    if ctx.filters.start is None and ctx.filters.end is None:
        return True
    month = _plan_month(line.planned, "publish")
    if month is None:
        return None
    if ctx.filters.start is not None and month < parse_month(ctx.filters.start):
        return False
    if ctx.filters.end is not None and month > parse_month(ctx.filters.end):
        return False
    return True


def build_signed(ctx: DashboardContext) -> SignedSeries:
    axis = _axis(ctx)
    index = {ym: i for i, ym in enumerate(axis)}
    planned = [0] * len(axis)
    approved = [0] * len(axis)
    signed = [0] * len(axis)
    consultations = without_month = unlinked = without_publish = 0

    selected_by_tender = _by_tender(ctx.lots)
    links = _confirmed_links(ctx)
    linked_plan_ns = {plan_n for n, plan_n in links.items() if n in selected_by_tender}
    field_filter = any(v is not None for v in (ctx.filters.zone, ctx.filters.procedure, ctx.filters.directorate))

    for line in ctx.plan:
        if line.kind != "tender":
            consultations += 1
            continue
        in_period = _counts_in_period(ctx, line)
        if in_period is None:
            without_publish += 1
            continue
        if not in_period:
            continue
        if field_filter and line.n not in linked_plan_ns:
            unlinked += 1
            continue
        month = _plan_month(line.planned, "notify")
        if month is None:
            without_month += 1
            continue
        if month in index:
            planned[index[month]] += 1

    approved_without_signature = 0
    for lots in selected_by_tender.values():
        board = _ym(_earliest(lots, "board_date"))
        signature = _ym(_earliest(lots, "signature_date"))
        if board is not None and signature is None:
            approved_without_signature += 1
        if board in index:
            approved[index[board]] += 1
        if signature in index:
            signed[index[signature]] += 1

    points: list[MonthPoint] = []
    cum = [0, 0, 0]
    for i, ym in enumerate(axis):
        cum = [cum[0] + planned[i], cum[1] + approved[i], cum[2] + signed[i]]
        points.append(MonthPoint(month=_label(ym), planned=planned[i], approved=approved[i], signed=signed[i],
                                 planned_cum=cum[0], approved_cum=cum[1], signed_cum=cum[2]))

    reference = min(max(_index((ctx.as_of.year, ctx.as_of.month)), _index(axis[0])), _index(axis[-1]))
    reference_month = _label((reference // 12, reference % 12 + 1))
    at_reference = next(p for p in points if p.month == reference_month)
    last = points[-1]

    if not any(p.planned or p.approved or p.signed for p in points):
        heading = Heading(key="signed.empty")
    elif not ctx.lots:
        heading = Heading(key="signed.noTrackedLots",
                          params={"plannedToDate": at_reference.planned_cum, "atMonth": reference_month})
    elif last.approved_cum > 0 and last.signed_cum == 0:
        heading = Heading(key="signed.noSignatureDates", params={
            "approved": last.approved_cum, "plannedToDate": at_reference.planned_cum, "atMonth": reference_month})
    else:
        heading = Heading(key="signed.progress", params={
            "signed": at_reference.signed_cum, "plannedToDate": at_reference.planned_cum, "atMonth": reference_month})

    return SignedSeries(
        months=points, reference_month=reference_month, consultations_excluded=consultations,
        plan_lines_without_month=without_month, plan_lines_unlinked_excluded=unlinked,
        plan_lines_without_publish_month=without_publish, approved_without_signature=approved_without_signature,
        heading=heading)


# ---- durations --------------------------------------------------------------------------------

def build_durations(ctx: DashboardContext) -> StepDurations:
    observed = proc_or.observed_step_durations(ctx.lots, ctx.as_of)
    threshold = observed.thin_threshold
    steps: list[StepDuration] = []
    for samples in observed.steps:
        days = sorted(samples.days)
        cases = len(days)
        thin = cases < threshold
        median = p25 = p75 = None
        if cases and not thin:
            median, p25, p75 = (int(np.quantile(days, q, method="lower")) for q in (0.5, 0.25, 0.75))
        steps.append(StepDuration(
            step=samples.step, cases=cases, thin=thin, values=days if thin else [], median=median, p25=p25,
            p75=p75, min=days[0] if cases else None, max=days[-1] if cases else None))
    anomalies = [DurationAnomaly(n=a.n, step=a.step, days=a.days) for a in observed.anomalies]

    total_cases = sum(s.cases for s in steps)
    ranged = [s for s in steps if not s.thin]
    if total_cases == 0:
        heading = Heading(key="durations.empty")
    elif not ranged:
        heading = Heading(key="durations.allThin", params={"cases": total_cases})
    else:
        slowest = ranged[0]
        for s in ranged[1:]:
            if s.median is not None and (slowest.median is None or s.median > slowest.median):
                slowest = s
        heading = Heading(key="durations.slowest",
                          params={"step": slowest.step, "median": slowest.median or 0, "cases": slowest.cases})
    return StepDurations(steps=steps, anomalies=anomalies, thin_threshold=threshold, heading=heading)


# ---- plan gaps --------------------------------------------------------------------------------

def _row(n: int, planned: tuple[int, int] | None, actual: tuple[int, int] | None) -> PlanGapRow:
    if planned is None:
        return PlanGapRow(n=n, planned_month=None, actual_month=_label(actual) if actual else None,
                          months_late=None, reason="no_planned_month")
    if actual is None:
        return PlanGapRow(n=n, planned_month=_label(planned), actual_month=None, months_late=None,
                          reason="not_started")
    return PlanGapRow(n=n, planned_month=_label(planned), actual_month=_label(actual),
                      months_late=_index(actual) - _index(planned), reason=None)


def _step(ctx: DashboardContext, step: PlanGapStepKey, rows: list[PlanGapRow]) -> PlanGapStep:
    rows = sorted(rows, key=lambda r: (r.reason is not None, -(r.months_late or 0), r.n))
    as_of_index = _index((ctx.as_of.year, ctx.as_of.month))
    overdue = sum(1 for r in rows if r.reason == "not_started" and r.planned_month is not None
                  and _index(parse_month(r.planned_month)) < as_of_index)
    late = sum(1 for r in rows if r.months_late is not None and r.months_late > 0)
    if not rows:
        heading = Heading(key="planGap.empty", params={"step": step})
    elif late:
        heading = Heading(key="planGap.late", params={"late": late, "total": len(rows), "step": step})
    else:
        heading = Heading(key="planGap.noneLate", params={"total": len(rows), "step": step})
    return PlanGapStep(
        step=step, source="tracking" if step == "launch" else "plan_link", rows=rows,
        missing_planned=sum(1 for r in rows if r.reason == "no_planned_month"),
        missing_actual=sum(1 for r in rows if r.reason == "not_started"),
        overdue_not_started=overdue, heading=heading)


def build_plan_gaps(ctx: DashboardContext) -> PlanGaps:
    by_tender = _by_tender(ctx.lots)
    steps: list[PlanGapStep] = [_step(ctx, "launch", [
        _row(n, _ym(_earliest(lots, "plan_month")), _ym(_earliest(lots, "tuneps_insertion")))
        for n, lots in by_tender.items()])]
    plan_lines = {p.n: p for p in ctx.plan if p.kind == "tender"}
    links = {m.n: m for m in ctx.matches.tenders if m.status == "confirmed" and m.plan_n is not None}
    for step in LINKED_STEPS:
        rows: list[PlanGapRow] = []
        for n, lots in by_tender.items():
            entry = links.get(n)
            if entry is None:
                continue
            line = plan_lines.get(entry.plan_n) if entry.plan_n is not None else None
            planned = _plan_month(line.planned, step) if line is not None else None
            gap = next((g for g in entry.steps if g.step == step), None)
            tracked = gap.tracked_step if gap is not None else None
            # Only the selected lots' dates count: the entry's own planned/actual/months_late span the whole tender.
            actual = _ym(_earliest(lots, tracked)) if tracked else None
            rows.append(_row(n, planned, actual))
        steps.append(_step(ctx, step, rows))
    return PlanGaps(steps=steps)
