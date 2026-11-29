"""The investor journey signals (#43): released cells of the analysed turns, per day, dimension and value.

Every number comes from the nightly summary through `service.breakdowns`, which already holds back any group with
fewer than MIN_SESSIONS sessions; the floor is judged again here, per day, and `n_sessions` is never added across
days. A value that is not a closed code of the analysis is dropped, so a stray row cannot reach the screen.
"""
from collections.abc import Iterable
from datetime import date

from modules.dalila_conversation import contract as dalila
from modules.insights.contract import JOURNEY_DIMENSIONS, MIN_SESSIONS, BreakdownRow, JourneySignalRow

EVENT = dalila.TURN_ANALYSED
_CODES: dict[str, frozenset[str]] = {
    "profile": frozenset(dalila.ANALYSIS_PROFILE_CODES), "intent": frozenset(dalila.ANALYSIS_INTENT_CODES),
    "stage": frozenset(dalila.ANALYSIS_STAGE_CODES), "sentiment": frozenset(dalila.ANALYSIS_SENTIMENT_CODES),
}


def build(day_from: date, day_to: date, rows: Iterable[BreakdownRow]) -> list[JourneySignalRow]:
    """The released rows of the window, ordered by day, dimension then value; the `all` group is not a signal."""
    kept = [
        JourneySignalRow(day=r.day, dimension=r.dimension, value=r.value, n_sessions=r.n_sessions)
        for r in rows
        if r.event_name == EVENT and day_from <= r.day <= day_to and r.dimension in JOURNEY_DIMENSIONS
        and r.value in _CODES[r.dimension] and r.n_sessions >= MIN_SESSIONS
    ]
    order = {name: i for i, name in enumerate(JOURNEY_DIMENSIONS)}
    return sorted(kept, key=lambda c: (c.day, order[c.dimension], c.value))
