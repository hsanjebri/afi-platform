"""Text normalisation and the views built on it (digit runs, skeleton, exact key).

Everything here is a single linear pass over the text. No function raises with a text in its message.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import chain, repeat

_LOWER_CONFUSABLES = {
    # Cyrillic
    "а": "a", "в": "b", "е": "e", "к": "k", "м": "m", "н": "h", "о": "o", "р": "p",
    "с": "c", "т": "t", "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d",
    "һ": "h", "ӏ": "l", "ԛ": "q", "ԝ": "w",
    # Greek
    "α": "a", "β": "b", "ε": "e", "ζ": "z", "η": "n", "ι": "i", "κ": "k", "μ": "u",
    "ν": "v", "ο": "o", "ρ": "p", "τ": "t", "υ": "u", "χ": "x",
}  # fmt: skip


def _build_confusables() -> dict[str, str]:
    table = dict(_LOWER_CONFUSABLES)
    for letter, latin in _LOWER_CONFUSABLES.items():
        capital = letter.upper()
        if capital != letter:
            table[capital] = "I" if letter == "ӏ" else latin.upper()
    return table


CONFUSABLES: dict[str, str] = _build_confusables()

_ARABIC_FOLD = {
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",
    "ة": "ه", "ہ": "ه",
    "ى": "ي", "ی": "ي", "ئ": "ي",
    "ؤ": "و",
    "ک": "ك",
}  # fmt: skip

_TATWEEL = "ـ"
_MINUS = "−"
_PLUS_WINDOW = 3


@dataclass(frozen=True)
class Normalised:
    text: str
    origin: tuple[int, ...]
    original: str = field(default="", compare=False, repr=False)


@dataclass(frozen=True)
class DigitRun:
    digits: str
    groups: tuple[int, ...]
    plus_before: bool
    written: str
    start: int
    end: int


@dataclass(frozen=True)
class Skeleton:
    text: str
    origin: tuple[int, ...]
    boundary: tuple[bool, ...]


def _structural(c: str) -> str | None:
    """Digit, dash and whitespace mapping; None when the character is not one of them."""
    digit = unicodedata.decimal(c, None)
    if digit is not None:
        return str(digit)
    if unicodedata.category(c) == "Pd" or c == _MINUS:
        return "-"
    if c.isspace():
        return " "
    return None


# invisible fillers that are not format characters (Hangul and Braille blanks, Khmer inherent vowels)
_FILLERS = frozenset("\u3164\u2800\uffa0\u115f\u1160\u17b4\u17b5")


def _dropped(c: str) -> bool:
    return unicodedata.category(c) == "Cf" or c == _TATWEEL or c in _FILLERS


def is_dropped(c: str) -> bool:
    """True for a character the normalisation removes (format characters, tatweel, invisible fillers)."""
    return _dropped(c)


@lru_cache(maxsize=8192)
def _map_char(ch: str, casefold: bool, confusables: bool) -> str:
    if _dropped(ch):
        return ""
    mapped = _structural(ch)
    if mapped is not None:
        return mapped
    out: list[str] = []
    for c in unicodedata.normalize("NFD", unicodedata.normalize("NFKC", ch)):
        if _dropped(c):
            continue
        mapped = _structural(c)
        if mapped is not None:
            out.append(mapped)
            continue
        if unicodedata.category(c) == "Mn":
            continue
        pieces = c.casefold() if casefold else c
        for p in pieces:
            if unicodedata.category(p) == "Mn":
                continue
            if confusables:
                p = CONFUSABLES.get(p, p)
            out.append(_ARABIC_FOLD.get(p, p))
    return "".join(out)


class TextTooLong(Exception):
    """The normalised text went past the length given by the caller."""


def normalise(
    original: str, *, casefold: bool = True, confusables: bool = True, max_chars: int | None = None
) -> Normalised:
    """Normalised view with an origin per character; raises TextTooLong as soon as it holds more than `max_chars`."""
    mapped = [_map_char(ch, casefold, confusables) for ch in original]
    lengths = list(map(len, mapped))
    total = sum(lengths)
    if max_chars is not None and total > max_chars:
        raise TextTooLong
    if total == len(original):  # one character each, the usual case
        origin = tuple(range(total))
    else:
        origin = tuple(chain.from_iterable(map(repeat, range(len(original)), lengths)))
    return Normalised("".join(mapped), origin, original)



def to_original(n: Normalised, start: int, end: int) -> tuple[int, int]:
    """Map the normalised span [start, end) to the original span; an empty span maps to an empty one."""
    size = len(n.text)
    if start < 0 or end < start or end > size:
        raise ValueError("span out of range")
    if start == end:
        if start < size:
            point = n.origin[start]
        else:
            point = n.origin[-1] + 1 if n.origin else 0
        return point, point
    return n.origin[start], n.origin[end - 1] + 1


_GROUP = re.compile(r"[0-9]+")
# one to three separators; a whitespace run (spaces, tabs, up to one blank line) is one
_GAP = re.compile(r"(?: {1,8}(?! )|[-./_()]){1,3}")
_GAP_MAX_CHARS = 16  # original characters between two digit groups, whitespace and invisible characters included
_GAP_SPACES = 3  # spaces or tabs on each side of a line break
_GAP_NEWLINES = 2  # at most one blank line


def gap_ok(n: Normalised, a: int, b: int) -> bool:
    """True when the normalised text [a, b) between two digit groups joins them into one number."""
    text = n.text
    if not _GAP.fullmatch(text, a, b):
        return False
    original = n.original
    if not original:
        return True
    before, after = n.origin[a - 1] + 1, n.origin[b]
    if after - before > _GAP_MAX_CHARS:
        return False
    newlines = original.count("\n", before, after)
    if newlines > _GAP_NEWLINES:
        return False
    if newlines == 0:
        return "    " not in text[a:b]
    # with line breaks, the spaces or tabs between two breaks or next to a digit group count separately
    run = 0
    for k in range(a, b):
        if text[k] != " ":
            run = 0
            continue
        if original[n.origin[k]] == "\n":
            run = 0
            continue
        run += 1
        if run > _GAP_SPACES:
            return False
    return True


def digit_runs(n: Normalised) -> list[DigitRun]:
    text = n.text
    runs: list[DigitRun] = []
    spans: list[tuple[int, int]] = []

    def emit() -> None:
        first, last = spans[0][0], spans[-1][1]
        start, end = to_original(n, first, last)
        plus = "+" in text[max(0, first - _PLUS_WINDOW) : first]
        digits = "".join(text[a:b] for a, b in spans)
        groups = tuple(b - a for a, b in spans)
        runs.append(DigitRun(digits, groups, plus, text[first:last], start, end))

    for m in _GROUP.finditer(text):
        a, b = m.span()
        if spans and gap_ok(n, spans[-1][1], a):
            spans.append((a, b))
            continue
        if spans:
            emit()
        spans = [(a, b)]
    if spans:
        emit()
    return runs


def skeleton(original: str) -> Skeleton:
    n = normalise(original, casefold=True, confusables=True)
    chars: list[str] = []
    origin: list[int] = []
    boundary: list[bool] = []
    gap = False
    for c, o in zip(n.text, n.origin):
        if not c.isalnum():
            gap = True
            continue
        if c == "0":
            c = "o"
        elif c == "1":
            c = "l"
        chars.append(c)
        origin.append(o)
        boundary.append(gap and len(chars) > 1)
        gap = False
    return Skeleton("".join(chars), tuple(origin), tuple(boundary))


def name_key(value: str) -> str:
    return skeleton(value).text


def exact_key(written: str) -> str:
    out: list[str] = []
    pending_space = False
    for c in written:
        if c.isspace():
            pending_space = True
            continue
        if pending_space and out:
            out.append(" ")
        pending_space = False
        digit = unicodedata.decimal(c, None)
        out.append(str(digit) if digit is not None else c)
    return "".join(out)
