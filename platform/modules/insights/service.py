"""insights implementation: event capture, nightly summaries, breakdowns and the Rassed dashboard views."""
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import Engine

from kernel.db import get_engine
from kernel.events import Event
from modules.insights import projection
from modules.insights import store as sql_store
from modules.insights.contract import (
    CAPTURED_EVENTS, BreakdownRow, CapturedEvent, CaptureOutcome, CaptureStore, DalilaDashboard,
    DalilaPhaseTwoPayload, DashboardFilters, JourneySignalRow, OfferTimeline, PlanGaps, RassedDashboard,
    SignedSeries, StepDurations, Summary, SummaryRebuild, Watchlist,
)

log = logging.getLogger(__name__)


def rassed_dashboard(filters: DashboardFilters, include_risk: bool) -> RassedDashboard:
    from modules.insights import dashboard
    return dashboard.rassed_dashboard(filters, include_risk)


def portfolio_status(filters: DashboardFilters, include_risk: bool = False) -> Summary:
    from modules.insights import dashboard_timeline
    return dashboard_timeline.build_summary(_load(filters, include_risk))


def offer_timeline(filters: DashboardFilters, include_risk: bool = False) -> OfferTimeline:
    from modules.insights import dashboard_timeline
    return dashboard_timeline.build_timeline(_load(filters, include_risk))


def expiry_watchlist(filters: DashboardFilters, include_risk: bool = False) -> Watchlist:
    from modules.insights import dashboard_timeline
    return dashboard_timeline.build_watchlist(_load(filters, include_risk))


def signed_plan_vs_reality(filters: DashboardFilters) -> SignedSeries:
    from modules.insights import dashboard_plan
    return dashboard_plan.build_signed(_load(filters, False))


def bottlenecks(filters: DashboardFilters) -> StepDurations:
    from modules.insights import dashboard_plan
    return dashboard_plan.build_durations(_load(filters, False))


def plan_vs_reality(filters: DashboardFilters) -> PlanGaps:
    from modules.insights import dashboard_plan
    return dashboard_plan.build_plan_gaps(_load(filters, False))


def _load(filters: DashboardFilters, include_risk: bool):
    from modules.insights import dashboard_context
    return dashboard_context.load_context(filters, include_risk=include_risk)


# --- event capture, nightly summaries, breakdowns --------------------------------------------------------------


MAX_WINDOW_DAYS = 366
_installed: CaptureStore | None = None  # a plain global: the Redis consumer runs handlers in its own thread


@contextmanager
def capture_store(new: CaptureStore) -> Iterator[CaptureStore]:
    global _installed
    previous = _installed
    _installed = new
    try:
        yield new
    finally:
        _installed = previous


def capture(event: Event, store: CaptureStore | None = None) -> CaptureOutcome:
    if event.name not in CAPTURED_EVENTS:
        return "ignored"
    captured: CapturedEvent | None = projection.project(event)
    if captured is None:
        return "rejected"
    chosen = store if store is not None else (_installed if _installed is not None else _sql_store())
    return "stored" if chosen.insert_event(captured) else "duplicate"


def _sql_store() -> CaptureStore:
    return sql_store.SqlCaptureStore(get_engine())


def _check_window(day_from: date, day_to: date) -> None:
    if day_from > day_to:
        raise ValueError("day_from must not be after day_to")
    if (day_to - day_from).days + 1 > MAX_WINDOW_DAYS:
        raise ValueError(f"the window spans more than {MAX_WINDOW_DAYS} days")


def rebuild_summaries(day_from: date, day_to: date, engine: Engine | None = None) -> SummaryRebuild:
    _check_window(day_from, day_to)
    return sql_store.rebuild(engine or get_engine(), day_from, day_to, projection.DIMENSIONS)


def rebuild_recent_summaries(days: int = 7, now: datetime | None = None,
                             engine: Engine | None = None) -> SummaryRebuild:
    """The last `days` complete Tunis days by the wall clock; never AS_OF."""
    eng = engine or get_engine()
    today = sql_store.tunis_date(eng, now or datetime.now(UTC))
    day_from, day_to = today - timedelta(days=days), today - timedelta(days=1)
    return rebuild_summaries(day_from, day_to, eng)


def dalila_dashboard(day_from: date, day_to: date, engine: Engine | None = None) -> DalilaDashboard:
    """Reads only `breakdowns` (so only released cells), `sector_breakdowns` (the sector cells of the days the release
    rule lets through) and the supply through dalila_tools' contract."""
    from modules.insights import dashboard_dalila
    _check_window(day_from, day_to)
    return dashboard_dalila.build(
        day_from, day_to,
        {name: breakdowns(day_from, day_to, name, engine) for name in dashboard_dalila.EVENTS},
        dashboard_dalila.load_supply(), sector_breakdowns(day_from, day_to, engine))


def dalila_phase_two(day_from: date, day_to: date, engine: Engine | None = None) -> DalilaPhaseTwoPayload:
    """Journey, language, channel and incentives; reads only `breakdowns`, so only released cells."""
    from modules.insights import dashboard_dalila_phase2
    _check_window(day_from, day_to)
    turns = breakdowns(day_from, day_to, dashboard_dalila_phase2.TURN_COMPLETED, engine)
    return dashboard_dalila_phase2.build(day_from, day_to, turns)


def investor_journey_signals(day_from: date, day_to: date, engine: Engine | None = None) -> list[JourneySignalRow]:
    """Reads only `breakdowns`, so only released cells."""
    from modules.insights import dashboard_journey
    _check_window(day_from, day_to)
    return dashboard_journey.build(day_from, day_to, breakdowns(day_from, day_to, dashboard_journey.EVENT, engine))


DEFAULT_DALILA_DAYS = 30


def resolve_dalila_window(start: date | None, end: date | None, now: datetime | None = None,
                          engine: Engine | None = None) -> tuple[date, date]:
    """Fill the missing bounds: `end` is yesterday in Tunis (today is still being written), `start` is 29 days before
    `end`, so the default window is the last 30 complete days. The clock is read only when `end` is missing."""
    if end is None:
        today = sql_store.tunis_date(engine or get_engine(), now or datetime.now(UTC))
        end = today - timedelta(days=1)
    if start is None:
        start = end - timedelta(days=DEFAULT_DALILA_DAYS - 1)
    return start, end


def breakdowns(day_from: date, day_to: date, event_name: str | None = None,
               engine: Engine | None = None) -> list[BreakdownRow]:
    _check_window(day_from, day_to)
    return projection.visible(sql_store.read_summary(engine or get_engine(), day_from, day_to, event_name))


def sector_breakdowns(day_from: date, day_to: date, engine: Engine | None = None) -> list[BreakdownRow]:
    """The only way out for sector cells (not in the contract): the raw summary rows of all events of the window go
    through `projection.release_sector`, so its condition (c) sees every Dalila view's rows."""
    _check_window(day_from, day_to)
    return projection.release_sector(sql_store.read_summary(engine or get_engine(), day_from, day_to, None))
