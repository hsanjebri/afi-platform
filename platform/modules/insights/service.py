"""insights implementation: event capture, nightly summaries and breakdowns; dashboard views not built yet (stub)."""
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
    CAPTURED_EVENTS, BreakdownRow, CapturedEvent, CaptureOutcome, CaptureStore, SummaryRebuild,
)

log = logging.getLogger(__name__)


def _planned(fn: str):
    raise NotImplementedError(f"insights.{fn} is planned, not built yet")


def expiry_watchlist(within_days):
    _planned("expiry_watchlist")


def portfolio_status():
    _planned("portfolio_status")


def bottlenecks():
    _planned("bottlenecks")


def plan_vs_reality():
    _planned("plan_vs_reality")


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


def breakdowns(day_from: date, day_to: date, event_name: str | None = None,
               engine: Engine | None = None) -> list[BreakdownRow]:
    _check_window(day_from, day_to)
    return projection.visible(sql_store.read_summary(engine or get_engine(), day_from, day_to, event_name))
