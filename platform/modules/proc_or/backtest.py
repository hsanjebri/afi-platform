"""Backtest: what Rassed would have said on a past day, compared with what happened since."""
from datetime import date

from kernel.config import get_settings
from modules.proc_contracts import contract as contracts
from modules.proc_contracts.contract import TenderLot
from modules.proc_or import service
from modules.proc_or.contract import (
    OPEN_STATUSES, BacktestResult, BacktestRow, Confusion, ORSettings, Outcome,
)
from modules.proc_or.risk import lot_risk


def outcome_of(lot: TenderLot, truth_date: date) -> tuple[Outcome, str]:
    """Outcome of a lot as known on truth_date (lot = today's data)."""
    if lot.status == "unsuccessful":
        return "unsuccessful", "lot infructueux"
    if lot.j120 is None:
        return "unknown", "J120 inconnue : J120 manquant"
    j120 = lot.j120.date()
    if lot.signature_date:
        signed = lot.signature_date.date()
        return ("on_time" if signed <= j120 else "expired"), f"signé le {signed}, J120 le {j120}"
    if j120 < truth_date:
        return "expired", f"non signé au {truth_date}, J120 le {j120} dépassé"
    return "open", f"non signé au {truth_date}, J120 le {j120} pas encore atteint"


def score(rows: list[BacktestRow], threshold: float = 0.5) -> tuple[float | None, Confusion]:
    scored = [r for r in rows if r.outcome in ("on_time", "expired") and r.predicted_risk is not None]
    c = Confusion(threshold=threshold)
    for r in scored:
        warned, expired = r.predicted_risk >= threshold, r.outcome == "expired"
        if warned and expired:
            c.warned_expired += 1
        elif warned:
            c.warned_on_time += 1
        elif expired:
            c.missed_expired += 1
        else:
            c.quiet_on_time += 1
    if not scored:
        return None, c
    brier = sum((r.predicted_risk - (r.outcome == "expired")) ** 2 for r in scored) / len(scored)
    return round(brier, 4), c


def backtest(ns: list[int], as_of: date, truth_date: date | None, settings: ORSettings,
             lots: list[TenderLot] | None = None) -> BacktestResult:
    truth = truth_date or get_settings().today()
    if as_of > truth:
        raise ValueError(f"as_of ({as_of}) must not be after truth_date ({truth})")
    today_lots = contracts.list_tenders() if lots is None else lots
    snap = contracts.snapshot_as_of(today_lots, as_of)
    # plan only feeds scheduler weights, unused here
    ctx = service.build_context(settings, snap, [], as_of)
    by_id = {t.id: t for t in today_lots}
    rows, not_open = [], []
    for t in snap:
        if t.n not in ns:
            continue
        if t.status not in OPEN_STATUSES:
            not_open.append(t.id)
            continue
        r = lot_risk(t, as_of, ctx.settings, ctx.samples, ctx.cal)
        outcome, basis = outcome_of(by_id[t.id], truth)
        rows.append(BacktestRow(
            lot_id=t.id, n=t.n, status_at_as_of=t.status, j120=r.j120, predicted_risk=r.risk,
            predicted_simulated=r.simulated, predicted_signature_p50=r.signature_p50,
            outcome=outcome, outcome_basis=basis, flags=r.flags))
    brier, confusion = score(rows)
    return BacktestResult(as_of=as_of, truth_date=truth, rows=rows, brier_score=brier, confusion=confusion,
                          not_open=not_open, run=ctx.run_info())
