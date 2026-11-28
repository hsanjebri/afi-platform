"""Grounding check: a model reply carries no quantity that no tool returned.

Pure: no I/O, no logging. Fact displays are located leftmost-longest in the reply; nothing inside a located
display is ever a problem. Outside the displays: digits, number words, vague quantifiers, counting articles and
measured claims are rejected, and the adjacency rules look at the words next to a display.
"""

import unicodedata
from collections.abc import Sequence

from modules.agent.contract import Fact
from modules.proc_assistant import numerals

SEPARATORS = numerals.SEPARATORS

UNMATCHED_DIGIT = "unmatched_digit"
USER_NUMBER_IN_REPLY = "user_number_in_reply"
UNIT_AFTER_VALUE = "unit_after_value"
SIGN_BEFORE_VALUE = "sign_before_value"
WORD_BETWEEN_VALUES = "word_between_values"
MISSING_TOOL_FACT = "missing_tool_fact"

PROBLEM_KINDS = (
    UNMATCHED_DIGIT,
    USER_NUMBER_IN_REPLY,
    numerals.NUMBER_WORD,
    numerals.VAGUE_QUANTITY,
    numerals.COUNT_ARTICLE,
    numerals.MEASURED_CLAIM,
    UNIT_AFTER_VALUE,
    SIGN_BEFORE_VALUE,
    WORD_BETWEEN_VALUES,
    MISSING_TOOL_FACT,
)


def _is_separator(ch: str) -> bool:
    return ch in SEPARATORS or unicodedata.category(ch) == "Zs"


def _is_word_char(ch: str) -> bool:
    return unicodedata.category(ch)[0] in "LMN"


def _is_letter_or_mark(ch: str) -> bool:
    return unicodedata.category(ch)[0] in "LM"


def _locate(text: str, displays: dict[str, Fact]) -> list[tuple[int, int, Fact]]:
    """Spans (start, end, fact), leftmost-longest, each bounded by a character that is not a letter or digit."""
    ordered = sorted(displays, key=len, reverse=True)
    spans: list[tuple[int, int, Fact]] = []
    i = 0
    while i < len(text):
        if i > 0 and _is_word_char(text[i - 1]):
            i += 1
            continue
        for display in ordered:
            end = i + len(display)
            if text.startswith(display, i) and (end == len(text) or not _is_word_char(text[end])):
                spans.append((i, end, displays[display]))
                i = end
                break
        else:
            i += 1
    return spans


def _word_after(segment: str) -> str:
    """The word at the start of `segment` once separators are skipped (`segment` follows a span)."""
    i = 0
    while i < len(segment) and _is_separator(segment[i]):
        i += 1
    j = i
    while j < len(segment) and _is_letter_or_mark(segment[j]):
        j += 1
    return segment[i:j]


def _word_before(segment: str) -> str:
    """The word at the end of `segment` once separators are skipped (`segment` precedes a span)."""
    j = len(segment)
    while j > 0 and _is_separator(segment[j - 1]):
        j -= 1
    i = j
    while i > 0 and _is_letter_or_mark(segment[i - 1]):
        i -= 1
    return segment[i:j]


def _single_word_gap(gap: str) -> bool:
    words = numerals.split_words(gap)
    if len(words) != 1:
        return False
    _, start, end = words[0]
    return all(_is_separator(ch) for ch in gap[:start] + gap[end:])


def grounding_problems(text: str, facts: Sequence[Fact]) -> list[str]:
    """Sorted unique problem kinds of a reply, `[]` when it is grounded."""
    text = unicodedata.normalize("NFC", text)
    displays: dict[str, Fact] = {}
    for fact in facts:
        display = unicodedata.normalize("NFC", fact.display)
        if not display:
            continue
        known = displays.get(display)
        if known is None or (known.source != "tool" and fact.source == "tool"):
            displays[display] = fact
    spans = _locate(text, displays)
    problems: set[str] = set()

    located = {text[start:end] for start, end, _ in spans}
    if any(fact.source == "user" for _, _, fact in spans):
        problems.add(USER_NUMBER_IN_REPLY)
    for fact in facts:
        display = unicodedata.normalize("NFC", fact.display)
        if fact.source == "tool" and display and display not in located:
            problems.add(MISSING_TOOL_FACT)

    cuts = [0]
    for start, end, _ in spans:
        cuts.extend((start, end))
    cuts.append(len(text))
    segments = [text[cuts[k]:cuts[k + 1]] for k in range(0, len(cuts), 2)]
    for segment in segments:
        if any(unicodedata.category(ch) in ("Nd", "No") for ch in segment):
            problems.add(UNMATCHED_DIGIT)
        problems.update(numerals.word_problems(segment))

    for k, (start, end, _) in enumerate(spans):
        after = _word_after(segments[k + 1])
        if after and numerals.is_unit_word(after):
            problems.add(UNIT_AFTER_VALUE)
        before = _word_before(segments[k])
        if before and numerals.is_sign_word(before):
            problems.add(SIGN_BEFORE_VALUE)
        if k + 1 < len(spans) and _single_word_gap(segments[k + 1]):
            problems.add(WORD_BETWEEN_VALUES)
    return sorted(problems)
