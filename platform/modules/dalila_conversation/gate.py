"""The gate a model-written introduction must pass before it is sent, on the final text.

Three checks, all on the text the visitor actually receives (after any rewrite):
- the shared grounding check of `modules.grounding` (a value in words, a unit word, a single word between values, a
  digit no tool returned). `missing_tool_fact` is left out on purpose: the tool facts are drawn by code on the
  cards, so their absence from the prose is expected and every reply would otherwise fall back;
- no lot-scoped value may appear in the prose (a lot id, an area, a score, a part, a source row): those live on
  the cards only, so a value can never sit next to the wrong lot;
- the count cited is the candidate count, and the ranking the agent saw is the ranking code computed: the cards
  about to be sent are always the code ones, so an agent output that is missing or differs refuses the prose.
"""
from collections.abc import Sequence

from modules.agent.contract import AgentReply, Fact
from modules.dalila_conversation.render import ranked_views
from modules.dalila_tools.contract import RankingResult
from modules.grounding.contract import grounding_problems

CARDS_ALLOWED_PROSE = frozenset({"candidates"})   # the only tool fact the model may cite
LOT_VALUE_IN_PROSE = "lot_value_in_prose"
COUNT_MISMATCH = "count_mismatch"
RANKED_MISMATCH = "ranked_mismatch"
IGNORED_GROUNDING = frozenset({"missing_tool_fact"})


def _cited(facts: Sequence[Fact]) -> list[Fact]:
    """The tool facts that name a path: the only ones the gate can place in the prose."""
    return [fact for fact in facts if fact.source == "tool" and fact.path is not None]


def gate_problems(final_text: str, reply: AgentReply, ranking: RankingResult,
                  agent_ranking: RankingResult | None, language: str | None = None) -> list[str]:
    """Sorted unique problems of a model-written introduction; empty when it may be sent.

    `ranking` is the one code computed first and `agent_ranking` the one the agent reported (`None` when the agent
    did not reach the tool). A missing or different agent ranking is `ranked_mismatch`. `language` is the reply
    language: German and Turkish number words are read for `de`/`tr` only.
    """
    problems = {p for p in grounding_problems(final_text, reply.facts, language) if p not in IGNORED_GROUNDING}
    facts = _cited(reply.facts)
    allowed = {fact.display for fact in facts if fact.path in CARDS_ALLOWED_PROSE}
    for fact in facts:
        display = fact.display
        if not display or display in allowed:
            # the count and a rank or a score can print the same digits; the count is allowed, so the display is
            continue
        if fact.path.startswith("ranked"):
            if display in final_text:
                problems.add(LOT_VALUE_IN_PROSE)
        elif display in final_text:
            problems.add(COUNT_MISMATCH)
    if agent_ranking is None or ranked_views(agent_ranking) != ranked_views(ranking):
        problems.add(RANKED_MISMATCH)
    return sorted(problems)
