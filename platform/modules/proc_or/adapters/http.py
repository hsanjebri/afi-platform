"""OR endpoints: read-only computations; nothing is decided or written (BF18)."""
from datetime import date

from fastapi import APIRouter, HTTPException, Query

from kernel import clock
from modules.proc_or.contract import (
    AssignmentRequest, AssignmentResult, BacktestResult, ORSettings, PaymentScheduleRequest, PaymentScheduleResult,
    PlanScheduleRequest, PlanScheduleResult, SaveResult, ScheduleRequest, ScheduleResult, TenderRisk, WhatIfRequest,
    WhatIfResult, assign_work, backtest, payment_schedule, plan_schedule, save_all, save_tender, schedule, tender_risk,
    what_if,
)

router = APIRouter(tags=["operations research"])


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


@router.post("/or/plan-schedule", response_model=PlanScheduleResult)
def post_plan_schedule(req: PlanScheduleRequest) -> PlanScheduleResult:
    """Annual plan placed under a monthly capacity given by the caller (CP-SAT). A proposal: humans decide."""
    return plan_schedule(req)


@router.post("/or/assignments", response_model=AssignmentResult)
def post_assignments(req: AssignmentRequest) -> AssignmentResult:
    """Work spread over people under the capacities given by the caller. Nothing is assigned."""
    return assign_work(req)


@router.post("/or/payment-schedule", response_model=PaymentScheduleResult)
def post_payment_schedule(req: PaymentScheduleRequest) -> PaymentScheduleResult:
    """Payment dates inside the article 103 limits, read from the rule catalogue. Nothing is ordered or paid."""
    try:
        return payment_schedule(req)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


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
    """Every open lot at or above the threshold, with what would save it (or why nothing can), read at the
    platform's facts date (Africa/Tunis)."""
    return save_all(threshold, as_of=clock.facts_date())
