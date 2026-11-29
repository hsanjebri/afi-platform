"""Question text for "ask the data": folding, tokens and Arabic prefix variants. Pure, no model."""
import re
import unicodedata
from dataclasses import dataclass

from modules.language.contract import normalize_arabic

MIN_LETTERS = 2
_APOSTROPHES = dict.fromkeys(map(ord, "'’‘ʼ`´"), " ")
_DIGITS = {**{0x0660 + i: str(i) for i in range(10)}, **{0x06F0 + i: str(i) for i in range(10)}}
_FIRST = ("في", "و", "ف")
_SECOND = ("ب", "ل", "ك")
_ARTICLE = "ال"
_J120 = re.compile(r"^j-?\s*120$")


@dataclass(frozen=True)
class Token:
    written: str                     # as the person typed it
    folded: str
    variants: tuple[str, ...]        # matching order, as written first


def fold(text: str) -> str:
    """NFKC, casefold, French accents removed, Arabic letters normalised, apostrophes as spaces, ASCII digits."""
    out = normalize_arabic(unicodedata.normalize("NFKC", text)).casefold()
    out = unicodedata.normalize("NFD", out)
    out = "".join(c for c in out if not unicodedata.category(c).startswith("M"))
    out = out.translate(_APOSTROPHES).translate(_DIGITS)
    return unicodedata.normalize("NFC", out)


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or unicodedata.category(ch).startswith("M")


def _pieces(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start: int | None = None
    for i, ch in enumerate(text):
        if _is_word_char(ch):
            if start is None:
                start = i
        elif start is not None:
            spans.append((start, i))
            start = None
    if start is not None:
        spans.append((start, len(text)))
    return spans


def _strip(word: str, prefix: str) -> str | None:
    if word.startswith(prefix) and len(word) - len(prefix) >= MIN_LETTERS:
        return word[len(prefix):]
    return None


def variants(folded: str) -> tuple[str, ...]:
    """The word as written, then without ال, then without one of في/و/ف, then ب/ل/ك, then ال (لل is ل + ال)."""
    seen: list[str] = [folded]

    def add(word: str | None) -> None:
        if word is not None and len(word) >= MIN_LETTERS and word not in seen:
            seen.append(word)

    add(_strip(folded, _ARTICLE))
    firsts = [folded] + [w for p in _FIRST if (w := _strip(folded, p)) is not None]
    for w1 in firsts:
        if w1 != folded:
            add(w1)
        seconds = [w1]
        for p in _SECOND:
            w2 = _strip(w1, p)
            if w2 is not None:
                seconds.append(w2)
                add(w2)
        for w2 in seconds:
            add(_strip(w2, _ARTICLE))
        if w1.startswith("لل"):
            add(_strip(w1, "لل"))
    return tuple(seen)


def tokens(text: str) -> list[Token]:
    """Tokens of a question; `j120`, `j-120` and `J 120` are one token `j120`."""
    out: list[Token] = []
    spans = _pieces(text)
    i = 0
    while i < len(spans):
        start, end = spans[i]
        folded = fold(text[start:end])
        if folded == "j" and i + 1 < len(spans) and fold(text[spans[i + 1][0]:spans[i + 1][1]]) == "120":
            end = spans[i + 1][1]
            folded = "j120"
            i += 1
        i += 1
        for part in folded.split():
            out.append(Token(text[start:end], part, variants(part)))
    return out


def term(text: str) -> tuple[str, ...]:
    """A vocabulary entry: folded tokens, leading ال removed."""
    out: list[str] = []
    for tok in tokens(text):
        stripped = _strip(tok.folded, _ARTICLE)
        out.append(stripped if stripped is not None else tok.folded)
    return tuple(out)
