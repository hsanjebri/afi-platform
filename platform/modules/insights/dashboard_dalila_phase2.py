"""Dalila phase 2 views (#40): visitor journey, language, arrival channel, incentive awareness.

Same rules as `dashboard_dalila`: cells come from `service.breakdowns`, which already holds back any group with fewer
than MIN_SESSIONS sessions. A held cell is absent, never 0. `n_sessions` is one day's distinct sessions and is never
added across days; the continuation rate is computed per day from two released cells, in code.
"""
from collections.abc import Sequence
from datetime import date
from typing import get_args

from modules.dalila_conversation.contract import Step
from modules.insights.contract import (
    BreakdownRow, ChannelCode, DalilaChannelCell, DalilaChannelView, DalilaIncentiveView, DalilaJourneyStep,
    DalilaLanguageCell, DalilaPhaseTwoPayload,
)

TURN_COMPLETED = "dalila_conversation.turn_completed"
STEP_ORDER: tuple[str, ...] = get_args(Step)
OPTIONAL_STEPS: tuple[str, ...] = ("sector",)
CHANNELS: tuple[str, ...] = get_args(ChannelCode)
# the languages this view publishes (`DalilaLanguageCell.language`); the conversation speaks more (en/de/tr, #268),
# those cells are dropped here rather than failing the cell model, until the view and its labels are widened
VIEW_LANGUAGES: tuple[str, ...] = get_args(DalilaLanguageCell.model_fields["language"].annotation)


def _turns(rows: Sequence[BreakdownRow], dimension: str) -> list[BreakdownRow]:
    return [r for r in rows if r.event_name == TURN_COMPLETED and r.dimension == dimension and r.n_events >= 1]


def build_journey(rows: Sequence[BreakdownRow]) -> list[DalilaJourneyStep]:
    """Sessions that reached each step, per day. Continuation = this step / the previous step of the same day,
    None for the first step or when either cell is not released. R7: an optional step (OPTIONAL_STEPS) is never the
    previous step of another, so the zone continuation stays against the governorate with or without a sector."""
    cells = {(r.day, r.value): r for r in _turns(rows, "step") if r.value in STEP_ORDER}
    out: list[DalilaJourneyStep] = []
    for (day, step), r in sorted(cells.items(), key=lambda kv: (kv[0][0], STEP_ORDER.index(kv[0][1]))):
        earlier = [s for s in STEP_ORDER[:STEP_ORDER.index(step)] if s not in OPTIONAL_STEPS]
        previous = cells.get((day, earlier[-1])) if earlier else None
        rate = r.n_sessions / previous.n_sessions if previous is not None else None
        out.append(DalilaJourneyStep(step=step, day=day, n_events=r.n_events, n_sessions=r.n_sessions,  # type: ignore[arg-type]
                                     continuation=rate))
    return out


def build_language(rows: Sequence[BreakdownRow]) -> list[DalilaLanguageCell]:
    return [
        DalilaLanguageCell(language=r.value, day=r.day, n_events=r.n_events, n_sessions=r.n_sessions)  # type: ignore[arg-type]
        for r in sorted(_turns(rows, "language"), key=lambda r: (r.day, r.value)) if r.value in VIEW_LANGUAGES
    ]


def build_channel(rows: Sequence[BreakdownRow]) -> DalilaChannelView:
    cells = [
        DalilaChannelCell(channel=r.value, day=r.day, n_events=r.n_events, n_sessions=r.n_sessions)  # type: ignore[arg-type]
        for r in sorted(_turns(rows, "channel"), key=lambda r: (r.day, r.value)) if r.value in CHANNELS
    ]
    return DalilaChannelView(status="ok", cells=cells)


def build_incentives() -> DalilaIncentiveView:
    """No event carries incentive awareness: the view says so instead of showing zeros."""
    return DalilaIncentiveView(status="not_collected", cells=[])


def build(day_from: date, day_to: date, turns: Sequence[BreakdownRow]) -> DalilaPhaseTwoPayload:
    return DalilaPhaseTwoPayload(
        day_from=day_from, day_to=day_to, journey=build_journey(turns), language=build_language(turns),
        channel=build_channel(turns), incentives=build_incentives())
