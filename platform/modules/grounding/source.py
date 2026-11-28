"""Source check: a text carries no quantity, date, article reference or link that its source text does not carry.

Pure: no I/O, no logging. The text and each source field are cut into chunks (D1), and chunks become whole facts
with a role (link, date, article, number). A fact of the text passes only if the identical (role, display) pair
was extracted from one source field. Links are never grounded and number words are never grounded.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from modules.grounding import fact_words, numerals, reply

LINK = "link"
DATE = "date"
ARTICLE = "article"
NUMBER = "number"

LINK_IN_TEXT = "link_in_text"
UNSOURCED_NUMBER = "unsourced_number"
UNSOURCED_DATE = "unsourced_date"
UNSOURCED_ARTICLE = "unsourced_article"

_UNSOURCED = {NUMBER: UNSOURCED_NUMBER, DATE: UNSOURCED_DATE, ARTICLE: UNSOURCED_ARTICLE}

SOURCE_PROBLEM_KINDS = (
    LINK_IN_TEXT,
    UNSOURCED_NUMBER,
    UNSOURCED_DATE,
    UNSOURCED_ARTICLE,
    reply.UNMATCHED_DIGIT,
    reply.INVISIBLE_CHARACTER,
    reply.PERCENT_SIGN,
    reply.UNIT_AFTER_VALUE,
    reply.SIGN_BEFORE_VALUE,
    numerals.NUMBER_WORD,
    numerals.VAGUE_QUANTITY,
    numerals.COUNT_ARTICLE,
    numerals.MEASURED_CLAIM,
)

_KEPT_SYMBOLS = frozenset("%‰°")
_SIGN_CHARS = frozenset("+−")
_ELISIONS = frozenset({"l", "d", "j", "n", "s", "m", "t", "c", "qu"})
_APOSTROPHES = "'’"
_NUMERIC_CATEGORIES = ("Nd", "Nl", "No")
_DATE_NUMERIC = (
    re.compile(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})"),
    re.compile(r"(\d{4})[/.\-](\d{1,2})[/.\-](\d{1,2})"),
)
_HOST_END = re.compile(r"[/?#:]")


@dataclass(frozen=True)
class SourceFact:
    """One whole token of the text: its role, its verbatim display and its offsets in the NFC text."""

    role: str
    display: str
    start: int
    end: int


@dataclass(frozen=True)
class _Chunk:
    text: str
    start: int
    end: int


def _is_decimal(ch: str) -> bool:
    return unicodedata.category(ch) == "Nd"


def _is_sign(ch: str) -> bool:
    return ch in _SIGN_CHARS or unicodedata.category(ch) == "Pd"


def _strippable(ch: str) -> bool:
    category = unicodedata.category(ch)
    if category[0] == "P":
        return ch not in _KEPT_SYMBOLS
    return category[0] == "S" and category != "Sc" and ch not in _KEPT_SYMBOLS


def _chunks(text: str) -> list[_Chunk]:
    """Chunks split on separators, with edge punctuation and symbols stripped; a sign before a digit stays."""
    raw: list[tuple[int, int]] = []
    start = None
    for index, ch in enumerate(text):
        if reply._is_separator(ch):
            if start is not None:
                raw.append((start, index))
                start = None
        elif start is None:
            start = index
    if start is not None:
        raw.append((start, len(text)))
    chunks = []
    for lo, hi in raw:
        while lo < hi and _strippable(text[lo]) and not (
            _is_sign(text[lo]) and lo + 1 < hi and _is_decimal(text[lo + 1])
        ):
            lo += 1
        while lo < hi and _strippable(text[hi - 1]):
            hi -= 1
        if lo < hi:
            chunks.append(_Chunk(text[lo:hi], lo, hi))
    return chunks


def _is_link(chunk: str) -> bool:
    if "://" in chunk:
        return True
    match = _HOST_END.search(chunk)
    host = chunk[: match.start()] if match else chunk
    if host.casefold().startswith("www."):
        return True
    at = chunk.find("@")
    if at != -1 and "." in chunk[at:]:
        return True
    labels = host.split(".")
    last = labels[-1]
    return (
        len(labels) > 1
        and 2 <= len(last) <= 24
        and last.isascii()
        and last.isalpha()
        and any(c.isascii() and c.isalnum() for label in labels[:-1] for c in label)
    )


def _keyword_class(chunk: str) -> str | None:
    """`month` or `article` when the chunk is exactly one such word, optionally with a leading elision."""
    words = numerals.split_words(chunk)
    if len(words) == 1:
        word, start, end = words[0]
        found = (start, end) == (0, len(chunk))
    elif len(words) == 2:
        (elision, s1, e1), (word, s2, e2) = words
        found = (
            s1 == 0
            and e2 == len(chunk)
            and s2 == e1 + 1
            and chunk[e1] in _APOSTROPHES
            and elision.casefold() in _ELISIONS
        )
    else:
        return None
    if not found:
        return None
    kind = fact_words.word_class(word)
    return kind if kind in (fact_words.MONTH, fact_words.ARTICLE) else None


def _has_class(chunk: str, kinds: tuple[str, ...]) -> bool:
    return any(fact_words.word_class(word) in kinds for word, _, _ in numerals.split_words(chunk))


def _has_numeric(chunk: str) -> bool:
    return any(unicodedata.category(ch) in _NUMERIC_CATEGORIES for ch in chunk)


def _is_day(chunk: str) -> bool:
    return (1 <= len(chunk) <= 2 and all(_is_decimal(c) for c in chunk)) or chunk.casefold() == "1er"


def _is_year(chunk: str) -> bool:
    return len(chunk) == 4 and all(_is_decimal(c) for c in chunk)


def extract_facts(text: str) -> list[SourceFact]:
    """Facts of a text, left to right: link, date, article, then number (see the shared definitions)."""
    text = unicodedata.normalize("NFC", text)
    chunks = _chunks(text)
    facts: list[SourceFact] = []

    def keyword(index: int) -> str | None:
        return _keyword_class(chunks[index].text) if index < len(chunks) else None

    i = 0
    while i < len(chunks):
        chunk = chunks[i]
        first = i
        role = None
        if _is_link(chunk.text):
            role = LINK
        elif any(p.fullmatch(chunk.text) for p in _DATE_NUMERIC):
            role = DATE
        elif _is_day(chunk.text) and keyword(i + 1) == fact_words.MONTH:
            role, i = DATE, i + 1
        elif keyword(i) == fact_words.MONTH:
            role = DATE
        if role == DATE and keyword(i) == fact_words.MONTH and i + 1 < len(chunks) and _is_year(chunks[i + 1].text):
            i += 1
        if role is None:
            if _has_class(chunk.text, (fact_words.MONTH, fact_words.DATE_WORD)):
                role = DATE
            elif keyword(i) == fact_words.ARTICLE:
                j = i + 1
                if j < len(chunks) and fact_words.is_number_sign(chunks[j].text):
                    j += 1
                if j < len(chunks) and _has_numeric(chunks[j].text):
                    i = j
                role = ARTICLE
            elif _has_class(chunk.text, (fact_words.ARTICLE,)):
                role = ARTICLE
            elif _has_numeric(chunk.text):
                role = NUMBER
        if role is not None:
            start, end = chunks[first].start, chunks[i].end
            facts.append(SourceFact(role, text[start:end], start, end))
        i += 1
    return facts


def source_problems(text: str, sources: Sequence[str]) -> list[str]:
    """Sorted unique problem kinds of `text` against the source fields, `[]` when it is grounded."""
    text = unicodedata.normalize("NFC", text)
    allowed: set[tuple[str, str]] = set()
    for field in sources:
        allowed.update((fact.role, fact.display) for fact in extract_facts(field))
    facts = extract_facts(text)
    problems: set[str] = set()
    for fact in facts:
        if fact.role == LINK:
            problems.add(LINK_IN_TEXT)
        elif (fact.role, fact.display) not in allowed:
            problems.add(_UNSOURCED[fact.role])

    problems.update(numerals.word_problems("".join(ch for ch in text if not reply._is_invisible(ch))))
    if any(reply._is_invisible(ch) for ch in text):
        problems.add(reply.INVISIBLE_CHARACTER)

    cuts = [0]
    for fact in facts:
        cuts.extend((fact.start, fact.end))
    cuts.append(len(text))
    segments = [reply._scan(text[cuts[k]:cuts[k + 1]], problems) for k in range(0, len(cuts), 2)]
    for k, fact in enumerate(facts):
        if fact.role != NUMBER:
            continue
        after = reply._word_after(segments[k + 1])
        if after and numerals.is_unit_word(after):
            problems.add(reply.UNIT_AFTER_VALUE)
        before = reply._word_before(segments[k])
        if before and numerals.is_sign_word(before):
            problems.add(reply.SIGN_BEFORE_VALUE)
    return sorted(problems)
