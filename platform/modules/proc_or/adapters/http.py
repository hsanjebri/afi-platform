"""OR endpoints: read-only computations; nothing is decided or written (BF18)."""
from fastapi import APIRouter, HTTPException, Query

from modules.proc_or.contract import (
    ORSettings, ScheduleRequest, ScheduleResult, TenderRisk, WhatIfRequest, WhatIfResult,
    schedule, tender_risk, what_if,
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
