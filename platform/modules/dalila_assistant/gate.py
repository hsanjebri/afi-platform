"""The gate a model-worded answer must pass before it is sent, on the final text the visitor receives.

Two shared checks:
- `grounding_problems` against the facts the agent saw (a digit no tool returned, a value in words, a unit word, ...).
  `missing_tool_fact` is left out on purpose, as in Dalila's guided gate: the tables drawn by code carry every fact,
  so the prose need not repeat them;
- `source_problems` against the citations shown under the answer (an unsourced article, date or number, a link).

An empty list means the text may be sent; anything else sends the route's code text instead.
"""
from modules.agent.contract import AgentReply
from modules.dalila_assistant.routes.base import RouteResult
from modules.grounding.contract import grounding_problems, source_problems

IGNORED_GROUNDING = frozenset({"missing_tool_fact"})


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
    return sorted(problems)
