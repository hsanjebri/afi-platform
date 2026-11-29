"""Quality and cost comparison of a replay against its recording. Pure code: no model scores anything.

Agreement is an exact choice (decide) or equal normalised text (generate, stream); similarity is the
ratio of `difflib.SequenceMatcher` over normalised words; numbers are counted as distinct tokens.
The result holds numbers only: no reply, no option, no prompt.
"""
import re
from collections.abc import Iterable
from difflib import SequenceMatcher

from modules.inference.contract import Comparison, Recording, ReplayOutcome

# error codes of an attempt that failed before anything was sent: it cannot have been billed
PRE_SEND_ERRORS = frozenset({"not_configured", "guard_unavailable", "guard_refused", "guard_skipped",
                             "scan_refused"})
_NON_WORD = re.compile(r"[\W_]+", re.UNICODE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def normalize_words(text: str) -> list[str]:
    """Casefolded words, punctuation read as a space."""
    return [w for w in _NON_WORD.sub(" ", text.casefold()).split(" ") if w]


def word_similarity(left: str, right: str) -> float:
    a, b = normalize_words(left), normalize_words(right)
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def numeric_tokens(text: str) -> set[str]:
    """Distinct numeric tokens (`120` and `121` are different; `1.5` is one token)."""
    return set(_NUMBER.findall(text))


def count_spend_unknown(rows: Iterable) -> int:
    """Meter rows of failed attempts that reached a provider and so may have been billed."""
    return sum(1 for row in rows if row.outcome == "failed" and row.error_kind not in PRE_SEND_ERRORS)


def compare(original: Recording, outcome: ReplayOutcome, failed_rows: int = 0) -> Comparison:
    """`failed_rows` is the number of possibly billed failed attempts counted from the replay's own meter."""
    expected = numeric_tokens(original.reply)
    if outcome.error_kind is not None or outcome.usage is None:
        return Comparison(agreement=0.0, similarity=0.0, numbers_preserved=0, numbers_expected=len(expected),
                          cost_usd=0.0, tokens=0, latency_ms=0, cost_known=False, spend_unknown=failed_rows,
                          error_kind=outcome.error_kind or "NoUsage")
    if original.operation == "decide":
        agree = outcome.chosen is not None and outcome.chosen == original.reply
    else:
        agree = normalize_words(outcome.reply) == normalize_words(original.reply)
    got = numeric_tokens(outcome.reply)
    usage = outcome.usage
    return Comparison(
        agreement=1.0 if agree else 0.0, similarity=word_similarity(original.reply, outcome.reply),
        numbers_preserved=len(expected & got), numbers_expected=len(expected), cost_usd=usage.cost_usd,
        tokens=usage.input_tokens + usage.output_tokens, latency_ms=usage.latency_ms,
        cost_known=usage.cost_usd > 0, spend_unknown=failed_rows)
