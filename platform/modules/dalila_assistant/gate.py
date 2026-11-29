"""The gate a model-worded answer must pass before it is sent, on the final text the visitor receives.

Two shared checks:
- `grounding_problems` against the facts the agent saw (a digit no tool returned, a value in words, a unit word, ...).
  `missing_tool_fact` is left out on purpose, as in Dalila's guided gate: the tables drawn by code carry every fact,
  so the prose need not repeat them;
- `source_problems` against the citations shown under the answer (an unsourced article, date or number, a link);

and one of its own: `database_lot_id` when the prose writes the database id of a lot in focus whose AFI lot number
is not that same number. People read lot numbers; ids stay in keys and links.

An empty list means the text may be sent; anything else sends the route's code text instead.
"""
import re
from typing import Any

from pydantic import BaseModel

from modules.agent.contract import AgentReply
from modules.dalila_assistant.routes.base import RouteResult
from modules.dalila_assistant.routes.place_fields import lot_number_key
from modules.grounding.contract import grounding_problems, source_problems

IGNORED_GROUNDING = frozenset({"missing_tool_fact"})
DATABASE_LOT_ID = "database_lot_id"
_NUMBER_FIELD = "lot_number"


def _lot_numbers(value: Any) -> set[str]:
    """Every `lot_number` value found in a tool output (nested models, lists and dicts)."""
    if isinstance(value, BaseModel):
        value = value.model_dump()
    found: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key == _NUMBER_FIELD and isinstance(item, str):
                found.add(item)
            else:
                found |= _lot_numbers(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            found |= _lot_numbers(item)
    return found


def writes_database_lot_id(text: str, result: RouteResult) -> bool:
    """True when the text holds, as a whole number, a focus lot's database id that is not a shown lot number."""
    shown = {lot_number_key(number) for number in _lot_numbers(result.output)}
    hidden = {lot_id for lot_id in result.focus.lot_ids if str(lot_id) not in shown}
    return any(int(found) in hidden for found in re.findall(r"\d+", text))


def citation_sources(result: RouteResult) -> list[str]:
    """The source texts a figure, date or article in the prose may come from: each citation's excerpt and title."""
    return [f"{citation.excerpt} {citation.title}" for citation in result.citations]


def gate_problems(text: str, reply: AgentReply, result: RouteResult, grounding_language: str | None) -> list[str]:
    """Sorted unique problems of a model-worded answer; empty only when it may be sent.

    `grounding_language` is the grounding check's language: `fr`, `ar`, `en`, `de`, `tr`, or `arabizi` for a reply
    in Arabic written in Latin letters.
    """
    problems = {p for p in grounding_problems(text, reply.facts, grounding_language) if p not in IGNORED_GROUNDING}
    problems.update(source_problems(text, citation_sources(result)))
    if writes_database_lot_id(text, result):
        problems.add(DATABASE_LOT_ID)
    return sorted(problems)
