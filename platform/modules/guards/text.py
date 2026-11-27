"""Text normalisation and the views built on it (digit runs, skeleton, exact key).

Everything here is a single linear pass over the text. No function raises with a text in its message.
"""

import unicodedata
from dataclasses import dataclass
from functools import lru_cache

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
_JOINERS = frozenset(" -./_()")
_MAX_SEPARATORS = 3
_PLUS_WINDOW = 3


@dataclass(frozen=True)
class Normalised:
    text: str
    origin: tuple[int, ...]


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
    chars: list[str] = []
    origin: list[int] = []
    for index, ch in enumerate(original):
        mapped = _map_char(ch, casefold, confusables)
        for m in mapped:
            chars.append(m)
            origin.append(index)
        if max_chars is not None and len(chars) > max_chars:
            raise TextTooLong
    return Normalised("".join(chars), tuple(origin))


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


def digit_runs(n: Normalised) -> list[DigitRun]:
    text = n.text
    size = len(text)
    runs: list[DigitRun] = []
    i = 0
    while i < size:
        if not _is_ascii_digit(text[i]):
            i += 1
            continue
        first = i
        last = i
        groups: list[int] = []
        group_start = i
        j = i
        while True:
            # j is a digit; extend the current group
            while j + 1 < size and _is_ascii_digit(text[j + 1]):
                j += 1
            groups.append(j - group_start + 1)
            last = j
            k = j + 1
            count = 0
            while k < size and count < _MAX_SEPARATORS and text[k] in _JOINERS:
                if text[k] == " ":  # a run of whitespace of any length is one separator
                    while k < size and text[k] == " ":
                        k += 1
                else:
                    k += 1
                count += 1
            if k < size and _is_ascii_digit(text[k]):
                group_start = k
                j = k
                continue
            break
        start, end = to_original(n, first, last + 1)
        plus = "+" in text[max(0, first - _PLUS_WINDOW) : first]
        digits = "".join(c for c in text[first : last + 1] if _is_ascii_digit(c))
        runs.append(DigitRun(digits, tuple(groups), plus, text[first : last + 1], start, end))
        i = last + 1
    return runs


def _is_ascii_digit(c: str) -> bool:
    return "0" <= c <= "9"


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
