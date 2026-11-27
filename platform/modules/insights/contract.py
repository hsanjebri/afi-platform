"""insights: Dashboard views (Rassed first): expiry watchlist, portfolio, bottlenecks, plan vs reality (stub).

Numbers come from proc_contracts / proc_or contracts, never from a model.
"""
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from typing import Literal, Protocol

from pydantic import BaseModel

from kernel.events import Event
from kernel.health import ModuleHealth, stub_health
from modules.audit.contract import ActorKind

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


MIN_SESSIONS = 5                # a breakdown is released only with at least this many distinct sessions
SUMMARY_TZ = "Africa/Tunis"     # a summary day is a calendar day in this zone
CAPTURED_EVENTS: tuple[str, ...] = (
    "proc_contracts.step_recorded",
    "proc_contracts.alert_raised",
    "proc_contracts.alert_acknowledged",
    "proc_contracts.alert_resolved",
    "proc_importers.import_completed",
)
CaptureOutcome = Literal["stored", "duplicate", "ignored", "rejected"]


class InsightsUnavailable(RuntimeError):
    """The event store cannot be reached; the event must be delivered again."""


class CapturedEvent(BaseModel):
    """The allowlisted projection of a bus event: codes, ids, counts and dates, never free text."""
    event_id: str
    name: str
    module: str
    at: datetime
    target_id: str | None
    session_ref: str | None
    session_key_fp: str | None
    actor_kind: ActorKind
    attrs: dict[str, str | int | bool]


class CaptureStore(Protocol):
    def insert_event(self, captured: CapturedEvent) -> bool:
        """True when stored, False when the event id was already there."""
        ...


class BreakdownRow(BaseModel):
    day: date
    event_name: str
    dimension: str
    value: str
    n_events: int
    n_sessions: int


class SummaryRebuild(BaseModel):
    day_from: date
    day_to: date
    events: int
    groups: int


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


def capture(event: Event) -> CaptureOutcome:
    """Project a bus event and store it once (keyed on the event id)."""
    from modules.insights import service
    return service.capture(event)


@contextmanager
def capture_store(store: CaptureStore) -> Iterator[CaptureStore]:
    """Install a store for the duration of the block; the previous one is restored on exit."""
    from modules.insights import service
    with service.capture_store(store) as installed:
        yield installed


def rebuild_summaries(day_from: date, day_to: date) -> SummaryRebuild:
    """Rebuild the daily summary for a window of Tunis days, in one transaction."""
    from modules.insights import service
    return service.rebuild_summaries(day_from, day_to)


def rebuild_recent_summaries(days: int = 7, now: datetime | None = None) -> SummaryRebuild:
    """Rebuild the last `days` complete Tunis days, by the wall clock."""
    from modules.insights import service
    return service.rebuild_recent_summaries(days, now)


def breakdowns(day_from: date, day_to: date, event_name: str | None = None) -> list[BreakdownRow]:
    """Summary groups with at least MIN_SESSIONS distinct sessions; smaller groups are omitted."""
    from modules.insights import service
    return service.breakdowns(day_from, day_to, event_name)


def health() -> ModuleHealth:
    return stub_health(__name__.split('.')[1], SCHEMA, PLANNED)
