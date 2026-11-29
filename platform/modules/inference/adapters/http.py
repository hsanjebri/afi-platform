"""Read-only route of the cost view (#23). It only translates HTTP to `contract.cost_report`."""
from datetime import datetime

from fastapi import APIRouter

from modules.inference.contract import CostReport, EngineStatus, cost_report, list_engines

router = APIRouter(tags=["inference"])


@router.get("/inference/costs", response_model=CostReport)
def get_inference_costs(since: datetime | None = None) -> CostReport:
    """Cost per task and model, from `since` (inclusive, ISO 8601) or from the start. Computed by code;
    a price that is still a placeholder is flagged `price_confirmed: false` (« prix non confirmé »)."""
    return cost_report(since)


@router.get("/inference/engines", response_model=list[EngineStatus])
def get_inference_engines() -> list[EngineStatus]:
    """Which model serves each task and whether its provider is configured. Read only: no key, no URL."""
    return list_engines()
