"""Read-only route of the cost view (#23). It only translates HTTP to `contract.cost_report`."""
from datetime import datetime

from fastapi import APIRouter

from modules.inference.contract import CostReport, cost_report

router = APIRouter(tags=["inference"])


@router.get("/inference/costs", response_model=CostReport)
def get_inference_costs(since: datetime | None = None) -> CostReport:
    """Cost per task and model, from `since` (inclusive, ISO 8601) or from the start. Computed by code;
    a price that is still a placeholder is flagged `price_confirmed: false` (« prix non confirmé »)."""
    return cost_report(since)
