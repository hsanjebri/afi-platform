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
import re
import unicodedata
from collections.abc import Sequence

from modules.agent.contract import AgentReply, Fact
from modules.dalila_conversation.contract import AnswerCitation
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


# ---- the tool routes of the free-text assistant (#297) -------------------------------------------------------------
# The ranking gate above is not loosened. A tool route answer may carry the figures its tool returned, and nothing else.

QUOTE_NOT_CITED = "quote_not_cited"
MISSING_REQUIRED_FACT = "missing_required_fact"
_QUOTED = re.compile(r"«([^»]+)»|“([^”]+)”|„([^“”]+)[“”]|\"([^\"]+)\"")


def citation_facts(citations: Sequence[AnswerCitation], first: int = 1) -> list[Fact]:
    """The figures a citation carries (its page, its version, a title with digits), as tool facts the text may cite."""
    facts: list[Fact] = []
    for index, citation in enumerate(citations, start=1):
        for path, display in (("page", str(citation.page) if citation.page is not None else ""),
                              ("version", citation.version or ""), ("document", citation.document)):
            if display and any(unicodedata.category(ch) == "Nd" for ch in display):
                facts.append(Fact(token=f"⟦F{first + len(facts)}⟧", display=display, kind="identifier", source="tool",
                                  tool="citation", path=f"citations.{index}.{path}"))
    return facts


def _folded(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def answer_gate_problems(final_text: str, facts: Sequence[Fact], citations: Sequence[AnswerCitation],
                         language: str | None = None) -> list[str]:
    """Sorted unique problems of a model-written tool-route answer; empty when it may be sent.

    The shared grounding check (a digit, a number word or a unit no tool returned; a vague quantity) runs on the
    facts of the tool plus the figures of the citations. `missing_tool_fact` is left out as for the ranking gate
    (the model may write less than the tool returned), except for facts the code marked `required`. A quoted span
    must be one of the cited quotes or titles, or a fact display: a citation the tool did not return is refused.
    """
    every = [*facts, *citation_facts(citations, len(facts) + 1)]
    problems = {p for p in grounding_problems(final_text, every, language) if p not in IGNORED_GROUNDING}
    text = unicodedata.normalize("NFC", final_text)
    for fact in facts:
        if fact.required and fact.display and fact.display not in text:
            problems.add(MISSING_REQUIRED_FACT)
    allowed = [_folded(item) for citation in citations for item in (citation.quote, citation.document) if item]
    allowed += [_folded(fact.display) for fact in facts if fact.display]
    for match in _QUOTED.finditer(final_text):
        span = _folded(next(group for group in match.groups() if group is not None))
        if span and not any(span in known for known in allowed):
            problems.add(QUOTE_NOT_CITED)
    return sorted(problems)


def checked_text(candidate: str, code_text: str, facts: Sequence[Fact], citations: Sequence[AnswerCitation],
                 language: str | None = None) -> tuple[str, bool, list[str]]:
    """(text to send, model_written, problems): the candidate when it passes the gate, else the code text exactly."""
    if not candidate.strip():
        return code_text, False, []
    problems = answer_gate_problems(candidate, facts, citations, language)
    if problems:
        return code_text, False, problems
    return candidate, True, []
