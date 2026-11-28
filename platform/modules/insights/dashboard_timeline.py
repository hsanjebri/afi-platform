"""Rassed dashboard: the ledger summary, the offer-validity timeline and the expiry watchlist."""
from datetime import date, timedelta

from modules.insights.contract import (
    Band, DateSpan, DialMark, Heading, MilestoneKey, OfferTimeline, RiskStatus, Summary, TimelineRow,
    UndatedLot, WatchBand, Watchlist, WatchRow,
)
from modules.insights.dashboard_context import TIMELINE_STATUSES, DashboardContext, is_dated, is_expired
from modules.proc_contracts.contract import TenderLot
from modules.proc_or.contract import LotRisk

WINDOW_DAYS = 121               # J120 = opening + 121 days
WATCHLIST_SHOWN = 12
MILESTONE_KEYS: tuple[MilestoneKey, ...] = ("j60", "j120_minus_45", "j90", "j120")
NOT_IN_PROGRESS = frozenset({"not_launched", "signed", "unsuccessful"})
URGENT_LEVELS = frozenset({"escalation", "overdue"})


def _day(value) -> date | None:
    return value.date() if value is not None else None


def _band(risk: LotRisk, j120: date) -> Band | None:
    p10, p50, p90 = risk.signature_p10, risk.signature_p50, risk.signature_p90
    if p10 is None or p50 is None or p90 is None:
        return None
    one_day = timedelta(days=1)
    if p90 <= j120:
        before, after = DateSpan(start=p10, end=p90), None
    elif p10 > j120:
        before, after = None, DateSpan(start=p10, end=p90)
    else:
        before, after = DateSpan(start=p10, end=j120), DateSpan(start=j120 + one_day, end=p90)
    return Band(p10=p10, p50=p50, p90=p90, before_j120=before, after_j120=after)


def _undated(lot: TenderLot) -> UndatedLot:
    return UndatedLot(lot_id=lot.id, n=lot.n, lot_index=lot.lot_index, reference=lot.reference,
                      status=lot.status)


def _timeline_row(ctx: DashboardContext, lot: TenderLot) -> TimelineRow:
    opening, j120 = _day(lot.opening), _day(lot.j120)
    days_left = (j120 - ctx.as_of).days
    expired = is_expired(lot, ctx.as_of)
    status: RiskStatus
    band: Band | None = None
    lot_risk = None
    if expired:
        status = "expired"
    elif not ctx.include_risk:
        status = "restricted"
    else:
        lot_risk = ctx.risks.get(lot.id)
        band = _band(lot_risk, j120) if lot_risk is not None and lot.id not in ctx.risk_failures else None
        status = "computed" if band is not None else "simulation_failed"
    risk = lot_risk.risk if band is not None and lot_risk is not None else None
    return TimelineRow(
        lot_id=lot.id, n=lot.n, lot_index=lot.lot_index, reference=lot.reference, status=lot.status,
        opening=opening, j120=j120, days_left=days_left, expired=expired,
        overrun_days=-days_left if days_left < 0 else 0, risk_status=status, band=band, risk=risk,
        risk_display=lot_risk.risk_display if risk is not None and lot_risk is not None else None)


def _universe(ctx: DashboardContext) -> tuple[list[tuple[TenderLot, TimelineRow]], list[UndatedLot]]:
    """Dated rows in display order (expired first by overrun, then by J120), and the lots without dates."""
    dated: list[tuple[TenderLot, TimelineRow]] = []
    undated: list[UndatedLot] = []
    for lot in ctx.lots:
        if lot.status not in TIMELINE_STATUSES:
            continue
        if is_dated(lot):
            dated.append((lot, _timeline_row(ctx, lot)))
        else:
            undated.append(_undated(lot))
    dated.sort(key=lambda pair: (0, -pair[1].overrun_days, pair[1].lot_id) if pair[1].expired
               else (1, pair[1].j120, pair[1].lot_id))
    undated.sort(key=lambda u: u.lot_id)
    return dated, undated


def build_summary(ctx: DashboardContext) -> Summary:
    dated, undated = _universe(ctx)
    rows = [row for _, row in dated]
    selected_ids = {lot.id for lot in ctx.lots}
    alerts = [a for a in ctx.alerts if a.lot_id in selected_ids]
    failed = sum(1 for row in rows if row.risk_status == "simulation_failed")
    return Summary(
        lots=len(ctx.lots),
        in_progress=sum(1 for lot in ctx.lots if lot.status not in NOT_IN_PROGRESS),
        under_evaluation=sum(1 for lot in ctx.lots if lot.status == "under_evaluation"),
        alerts=len(alerts),
        urgent=sum(1 for a in alerts if a.level in URGENT_LEVELS),
        j120_expired=sum(1 for row in rows if row.expired),
        missing_dates=len(undated),
        risk_not_computed=len(undated) + failed if ctx.include_risk else None)


def _timeline_heading(ctx: DashboardContext, rows: list[TimelineRow], undated: list[UndatedLot]) -> Heading:
    total = len(rows)
    if not rows:
        if not undated:
            return Heading(key="timeline.empty")
        return Heading(key="timeline.onlyUndated", params={"undated": len(undated)})
    expired = sum(1 for r in rows if r.expired)
    if expired:
        return Heading(key="timeline.expired", params={"expired": expired, "total": total})
    if ctx.include_risk:
        at_risk = sum(1 for r in rows if r.band is not None and r.band.after_j120 is not None)
        if at_risk:
            return Heading(key="timeline.atRisk", params={"atRisk": at_risk, "total": total})
        if all(r.risk_status == "computed" for r in rows if not r.expired):
            return Heading(key="timeline.allWithin", params={"total": total})
    return Heading(key="timeline.noneExpired", params={"total": total})


def build_timeline(ctx: DashboardContext) -> OfferTimeline:
    dated, undated = _universe(ctx)
    rows = [row for _, row in dated]
    domain_start = domain_end = None
    if rows:
        domain_start = min([ctx.as_of, *(r.opening for r in rows)])
        latest = [ctx.as_of, *(r.j120 for r in rows), *(r.band.p90 for r in rows if r.band is not None)]
        domain_end = max(latest) + timedelta(days=1)
    return OfferTimeline(rows=rows, undated=undated, today=ctx.as_of, domain_start=domain_start,
                         domain_end=domain_end, heading=_timeline_heading(ctx, rows, undated))


def _fraction(days: int) -> float:
    return round(min(max(days / WINDOW_DAYS, 0), 1), 4)


def _milestones(lot: TenderLot, opening: date) -> list[DialMark]:
    marks: list[DialMark] = []
    for key in MILESTONE_KEYS:
        when = _day(getattr(lot, key))
        marks.append(DialMark(key=key, date=when,
                              fraction=None if when is None else round((when - opening).days / WINDOW_DAYS, 4)))
    return marks


def _watch_band(lot: TenderLot, expired: bool, as_of: date) -> WatchBand:
    if expired:
        return "expired"
    j60, j90 = _day(lot.j60), _day(lot.j90)
    if j90 is not None and as_of >= j90:
        return "critical"
    if j60 is not None and as_of >= j60:
        return "watch" if j90 is not None else "unknown"
    if j60 is not None:
        return "safe"
    return "unknown"


def _watch_row(ctx: DashboardContext, lot: TenderLot, row: TimelineRow) -> WatchRow:
    elapsed = (ctx.as_of - row.opening).days
    marks = _milestones(lot, row.opening)
    upcoming = next((m for m in marks if m.date is not None and m.date >= ctx.as_of), None)
    lot_risk = ctx.risks.get(lot.id) if row.risk_status == "computed" else None
    return WatchRow(
        lot_id=row.lot_id, n=row.n, lot_index=row.lot_index, reference=row.reference, status=row.status,
        opening=row.opening, j120=row.j120, days_left=row.days_left, overrun_days=row.overrun_days,
        elapsed_days=elapsed, window_days=WINDOW_DAYS, dial_fraction=_fraction(elapsed),
        band=_watch_band(lot, row.expired, ctx.as_of), milestones=marks, next_milestone=upcoming,
        risk_status=row.risk_status, risk=row.risk, risk_display=row.risk_display,
        risk_label=lot_risk.label if lot_risk is not None else None,
        blocking_step=ctx.blocking_steps.get(lot.id) if row.risk_status == "computed" else None)


def build_watchlist(ctx: DashboardContext) -> Watchlist:
    dated, undated = _universe(ctx)
    total = len(dated)
    rows = [_watch_row(ctx, lot, row) for lot, row in dated[:WATCHLIST_SHOWN]]
    if not dated:
        heading = (Heading(key="watchlist.empty") if not undated
                   else Heading(key="watchlist.onlyUndated", params={"undated": len(undated)}))
    else:
        heading = Heading(key="watchlist.count",
                          params={"total": total, "shown": len(rows), "undated": len(undated)})
    return Watchlist(rows=rows, undated=undated, total=total, shown=len(rows), heading=heading)
