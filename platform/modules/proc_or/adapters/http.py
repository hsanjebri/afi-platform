"""OR endpoints: read-only computations; nothing is decided or written (BF18)."""
import hashlib
import threading
from datetime import date

from fastapi import APIRouter, HTTPException, Query

from kernel.config import get_settings
from modules.proc_contracts import contract as contracts
from modules.proc_or.contract import (
    BacktestResult, OpenRisks, ORSettings, SaveResult, ScheduleRequest, ScheduleResult, TenderRisk, WhatIfRequest,
    WhatIfResult, backtest, open_lot_risks, save_all, save_tender, schedule, tender_risk, what_if,
)

router = APIRouter(tags=["operations research"])

# GET /or/risks: one Monte Carlo run per day and per state of the lots, kept in memory (#74). The key holds a
# fingerprint of the lots, so a step recorded during the day gives a fresh result instead of a stale one.
_RISKS_CACHE: dict[tuple[date, str], OpenRisks] = {}
_RISKS_CACHE_MAX = 8
_RISKS_LOCK = threading.Lock()


def _lots_fingerprint() -> str:
    lots = contracts.list_tenders()
    return hashlib.sha256("\n".join(t.model_dump_json() for t in lots).encode()).hexdigest()


def clear_risks_cache() -> None:
    with _RISKS_LOCK:
        _RISKS_CACHE.clear()


@router.get("/or/risks", response_model=OpenRisks)
def get_open_risks() -> OpenRisks:
    """Offer-expiry risk of every open lot (Monte Carlo, simulé; expired lots are facts, "constaté"), with the
    signature p10 / p50 / p90, the step in progress and the days left to J120. Cached in memory per as_of."""
    key = (get_settings().today(), _lots_fingerprint())
    with _RISKS_LOCK:
        hit = _RISKS_CACHE.get(key)
    if hit is not None:
        return hit
    lots, run = open_lot_risks()
    res = OpenRisks(as_of=run.as_of, lots=lots, run=run)
    with _RISKS_LOCK:
        _RISKS_CACHE[key] = res
        while len(_RISKS_CACHE) > _RISKS_CACHE_MAX:
            _RISKS_CACHE.pop(next(iter(_RISKS_CACHE)))
    return res


@router.get("/tenders/{n}/risk", response_model=TenderRisk)
def get_tender_risk(n: int, n_runs: int = Query(10_000, ge=100, le=200_000), seed: int = 42) -> TenderRisk:
    """Offer-expiry risk (Monte Carlo, simulé) and critical path for every lot of tender n."""
    res = tender_risk(n, ORSettings(n_runs=n_runs, seed=seed))
    if res is None:
        raise HTTPException(404, f"tender {n} not found")
    return res


@router.post("/or/schedule", response_model=ScheduleResult)
def post_schedule(req: ScheduleRequest) -> ScheduleResult:
    """Proposed commission / board sessions (CP-SAT). A proposal: humans decide."""
    return schedule(req)


@router.post("/or/what-if", response_model=WhatIfResult)
def post_what_if(req: WhatIfRequest) -> WhatIfResult:
    return what_if(req)


@router.get("/or/backtest", response_model=BacktestResult)
def get_backtest(as_of: date, n: list[int] = Query([1, 2, 3, 4, 5]),
                 truth_date: date | None = None) -> BacktestResult:
    """Replay tenders as known on `as_of` (no look-ahead) and compare with what happened by
    `truth_date` (default today): predicted risk per lot, outcome, Brier score."""
    try:
        return backtest(n, as_of, truth_date)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/tenders/{n}/save", response_model=list[SaveResult])
def get_save_tender(n: int, threshold: float = Query(0.5, gt=0, le=1)) -> list[SaveResult]:
    """What would save each lot of tender n: smallest set of actions under the threshold.
    Proposals only: nothing is scheduled or sent."""
    res = save_tender(n, threshold)
    if not res:
        raise HTTPException(404, f"tender {n} not found")
    return res


@router.get("/or/save", response_model=list[SaveResult])
def get_save_all(threshold: float = Query(0.5, gt=0, le=1)) -> list[SaveResult]:
    """Every open lot at or above the threshold, with what would save it (or why nothing can)."""
    return save_all(threshold)
