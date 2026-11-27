"""insights: Dashboard views (Rassed first): expiry watchlist, portfolio, bottlenecks, plan vs reality (stub).

Numbers come from proc_contracts / proc_or contracts, never from a model.
"""
from datetime import date

from pydantic import BaseModel

from kernel.health import ModuleHealth, stub_health

SCHEMA = 'insights'  # PostgreSQL schema owned by this module
PLANNED = ['expiry_watchlist', 'portfolio_status', 'bottlenecks', 'plan_vs_reality']


class WatchlistItem(BaseModel):
    lot_id: str
    n: int
    status: str
    j120: date
    days_left: int
    risk: float | None              # proc_or Monte Carlo, label "simulé"
    label: str = "simulé"


class PortfolioStatus(BaseModel):
    as_of: date
    lots_by_status: dict[str, int]
    amount_by_status_tnd: dict[str, float]


class StepBottleneck(BaseModel):
    step: str
    n_observed: int
    median_days: float
    p90_days: float
    target_days: int | None = None  # internal target if active (e.g. 15-day evaluation)


class PlanGap(BaseModel):
    plan_id: str
    tender_n: int | None
    step: str
    planned_month: str              # YYYY-MM
    actual_month: str | None
    months_late: int | None


def expiry_watchlist(within_days: int = 30) -> list[WatchlistItem]:
    """Open lots whose J120 falls within the window, riskiest first."""
    from modules.insights import service
    return service.expiry_watchlist(within_days)


def portfolio_status() -> PortfolioStatus:
    """Lots and amounts by status."""
    from modules.insights import service
    return service.portfolio_status()


def bottlenecks() -> list[StepBottleneck]:
    """Observed duration per step."""
    from modules.insights import service
    return service.bottlenecks()


def plan_vs_reality() -> list[PlanGap]:
    """Annual plan months against actual dates."""
    from modules.insights import service
    return service.plan_vs_reality()


def health() -> ModuleHealth:
    return stub_health(__name__.split('.')[1], SCHEMA, PLANNED)
