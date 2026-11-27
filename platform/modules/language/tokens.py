"""Fact tokens: numbers with sign, separators and unit, identifiers, URLs, e-mails.

Facts come from code. Everything here is a single left-to-right pass over characters, with no
regular expression, so the cost is linear in the length of the text.
"""

import unicodedata
from collections.abc import Collection
from dataclasses import dataclass

TRIM = ".,;:!?()[]{}\"'«»…“”‘’،؛؟"
JOINERS = frozenset("-−_/.:,٫٬")
SPACE_GROUPERS = frozenset("    ")
SIGNS = frozenset("-−+")
DIGITS = frozenset("0123456789")
DIGITS_AND_JOINERS = DIGITS | JOINERS
NUMBER_SEPARATORS = frozenset(".,٫٬")
CURRENCY_PREFIXES = {"€": "EUR", "$": "USD"}
UNIT_LOOKAHEAD = 12

UNITS: dict[str, tuple[str, ...]] = {
    "TND": ("TND", "DT", "DTN", "dinar", "dinars", "د.ت", "دت", "دينار", "دنانير"),
    "MTND": ("MD", "MDT", "م.د"),
    "EUR": ("EUR", "€", "euro", "euros", "يورو"),
    "USD": ("USD", "$", "dollar", "dollars", "دولار"),
    "PCT": ("%", "٪", "بالمائة", "بالمئة"),
    "M2": ("m2", "m²", "م2", "م²"),
    "M3": ("m3", "m³", "م3", "م³"),
    "KM": ("km", "كم"),
    "HA": ("ha", "هكتار"),
    "KG": ("kg", "كغ"),
}
_UNIT_LOOKUP: dict[str, str] = {
    form.casefold(): unit for unit, forms in UNITS.items() for form in forms
}
_UNIT_FIRST = frozenset(form[0] for form in _UNIT_LOOKUP)
_GROUP_TO_DOT = {ord(c): "." for c in NUMBER_SEPARATORS}


@dataclass(frozen=True)
class FactToken:
    kind: str  # num, amb, cmp, id, url, email
    canonical: str
    raw: str
    start: int
    end: int


@dataclass(frozen=True)
class Chunk:
    start: int  # span of the whole whitespace-delimited chunk
    end: int
    raw: str
    core: str  # raw trimmed of TRIM
    kind: str  # url, email, handle, word
    core_start: int = 0


def normalize_digits(text: str) -> str:
    """Map every decimal digit of every script to its ASCII digit. Length is preserved."""
    if text.isascii():
        return text
    out = []
    for c in text:
        if c.isascii():
            out.append(c)
        else:
            d = unicodedata.decimal(c, None)
            out.append(c if d is None else chr(48 + d))
    return "".join(out)


def _is_run_char(c: str) -> bool:
    return c.isalnum() or (not c.isascii() and unicodedata.category(c) in ("Mn", "Mc"))


def chunks(text: str) -> list[Chunk]:
    result: list[Chunk] = []
    pos = 0
    for raw in text.split():
        start = text.find(raw, pos)  # pieces come in order, so this finds it at once
        end = start + len(raw)
        left = raw.lstrip(TRIM)
        core = left.rstrip(TRIM)
        result.append(Chunk(start, end, raw, core, _chunk_kind(core), start + (len(raw) - len(left))))
        pos = end
    return result


def _chunk_kind(core: str) -> str:
    if core[:8].lower().startswith(("http://", "https://", "www.")):
        return "url"
    at = core.find("@")
    if at >= 1 and core.find(".", at + 1) != -1:
        return "email"
    if core[:1] in ("@", "#"):
        return "handle"
    return "word"


def is_arabizi_word(run: str, arabizi_words: Collection[str]) -> bool:
    """A joiner-free run whose case-folded form is an entry of the word list."""
    if not run or any(c in JOINERS for c in run):
        return False
    return normalize_digits(run).casefold() in arabizi_words


def letter_counts(text: str) -> tuple[int, int]:
    """(Arabic letters, Latin letters)."""
    arabic = latin = 0
    for c in text:
        if not c.isalpha():
            continue
        if c.isascii():
            latin += 1
            continue
        o = ord(c)
        if 0x600 <= o <= 0x6FF or 0x750 <= o <= 0x77F or 0x8A0 <= o <= 0x8FF or 0xFB50 <= o <= 0xFEFF:
            arabic += 1
        elif unicodedata.name(c, "").startswith("LATIN"):
            latin += 1
    return arabic, latin


# ---------------------------------------------------------------- numbers

def _parse_number(body: str) -> tuple[str, str, str | None, bool] | None:
    """Read a body of digits and number separators.

    Returns (kind, integer digits, fraction digits or None, has grouping) with kind num or amb,
    or None when the body is not one well-formed number (then it is a cmp token).
    """
    seps = [(i, c) for i, c in enumerate(body) if c not in DIGITS]
    if not seps:
        return "num", body, None, False
    kinds = {c for _, c in seps}
    if not kinds <= NUMBER_SEPARATORS:
        return None
    last_char = seps[-1][1]
    dec: int | None = None  # index into seps of the decimal separator
    if "٫" in kinds:
        if sum(1 for _, c in seps if c == "٫") != 1 or last_char != "٫":
            return None
        dec = len(seps) - 1
    elif "." in kinds and "," in kinds:
        if last_char not in ".," or sum(1 for _, c in seps if c == last_char) != 1:
            return None
        dec = len(seps) - 1
    elif "٬" in kinds and len(kinds) > 1:
        other = next(c for c in kinds if c != "٬")
        if len(kinds) != 2 or last_char != other or sum(1 for _, c in seps if c == other) != 1:
            return None
        dec = len(seps) - 1
    elif len(seps) == 1 and last_char != "٬":
        pos = seps[0][0]
        left, right = body[:pos], body[pos + 1:]
        if 1 <= len(left) <= 3 and len(right) == 3:
            return "amb", body, None, True
        dec = 0
    # every other separator is a grouping separator
    grouping_chars = {c for k, (_, c) in enumerate(seps) if k != dec}
    if len(grouping_chars) > 1:
        return None
    if dec is None:
        int_part, frac = body, None
    else:
        pos = seps[dec][0]
        int_part, frac = body[:pos], body[pos + 1:]
    if grouping_chars:
        parts = int_part.translate(_GROUP_TO_DOT).split(".")
        if not 1 <= len(parts[0]) <= 3 or any(len(p) != 3 for p in parts[1:]):
            return None
        int_digits = "".join(parts)
    else:
        int_digits = int_part
    return "num", int_digits, frac, bool(grouping_chars)


@dataclass
class _Num:
    kind: str
    sign: str
    int_digits: str
    frac: str | None
    amb_body: str
    unit: str
    start: int
    end: int
    run_start: int
    mergeable: bool

    def canonical(self) -> str:
        if self.kind == "amb":
            value = self.amb_body
        else:
            value = self.int_digits + ("" if self.frac is None else "." + self.frac)
        return self.sign + value + (" " + self.unit if self.unit else "")


def _unit_after(n: str, pos: int) -> tuple[str, int] | None:
    """A unit directly at pos, or after exactly one space. Returns (class, end)."""
    if pos < len(n) and n[pos] in SPACE_GROUPERS:
        pos += 1
    if pos >= len(n) or n[pos].casefold()[:1] not in _UNIT_FIRST:
        return None
    for length in range(min(UNIT_LOOKAHEAD, len(n) - pos), 0, -1):
        unit = _UNIT_LOOKUP.get(n[pos:pos + length].casefold())
        if unit is None:
            continue
        end = pos + length
        if end < len(n) and n[end].isalnum():
            continue
        return unit, end
    return None


def _scan(text: str, arabizi_words: Collection[str]) -> tuple[list[FactToken], list[str], list[tuple[int, int]]]:
    """One pass. Returns (fact tokens sorted by start, words, fact spans) with words case-folded."""
    n = normalize_digits(text)
    other_tokens: list[FactToken] = []
    lowered = text.lower()
    if "@" in text or "http" in lowered or "www." in lowered:
        pieces: list[str] = []
        last = 0
        for chunk in chunks(text):
            if chunk.kind in ("url", "email"):
                s = chunk.core_start
                e = s + len(chunk.core)
                other_tokens.append(FactToken(chunk.kind, chunk.core, chunk.core, s, e))
                pieces.append(n[last:s])
                pieces.append(" " * (e - s))
                last = e
        pieces.append(n[last:])
        n = "".join(pieces)
    size = len(n)

    toks: list[_Num | FactToken] = []
    words: list[str] = []
    consumed = 0
    i = 0
    while i < size:
        if not _is_run_char(n[i]):
            i += 1
            continue
        j = i + 1
        while j < size:
            c = n[j]
            if _is_run_char(c):
                j += 1
            elif c in JOINERS and j + 1 < size and _is_run_char(n[j + 1]):
                j += 2
            else:
                break
        s, e = i, j
        i = j
        if s < consumed:
            continue
        run = n[s:e]
        chars = set(run)
        if DIGITS.isdisjoint(chars):
            _split_words(run, words)
            continue
        has_joiner = not JOINERS.isdisjoint(chars)
        has_other = not chars <= DIGITS_AND_JOINERS
        parsed = None
        unit = ""
        end = e
        if has_other:
            if not has_joiner and run.casefold() in arabizi_words:
                words.append(run.casefold())
                continue
            k = 0
            while k < len(run) and (run[k] in DIGITS or run[k] in NUMBER_SEPARATORS):
                k += 1
            attached = _UNIT_LOOKUP.get(run[k:].casefold())
            if attached and k and run[k - 1] in DIGITS:
                parsed = _parse_number(run[:k])
                if parsed is not None:
                    unit = attached
            if parsed is None:
                toks.append(FactToken("id", run, text[s:e], s, e))
                consumed = e
                continue
        else:
            parsed = _parse_number(run)
            if parsed is None:
                toks.append(FactToken("cmp", run, text[s:e], s, e))
                consumed = e
                continue
        kind, int_digits, frac, grouped = parsed
        start = s
        sign = ""
        if s - 1 >= consumed and n[s - 1] in SIGNS and (s == 1 or not _is_run_char(n[s - 2])):
            sign = "-" if n[s - 1] in "-−" else "+"
            start = s - 1
        if not unit:
            p = start - 1
            if p >= consumed and n[p] in SPACE_GROUPERS:
                p -= 1
            if p >= consumed and n[p] in CURRENCY_PREFIXES:
                unit = CURRENCY_PREFIXES[n[p]]
                start = p
            else:
                found = _unit_after(n, e)
                if found:
                    unit, end = found
        cur = _Num(kind, sign, int_digits, frac, run, unit, start, end, s,
                   kind == "num" and not grouped and frac is None and 1 <= len(int_digits) <= 3
                   and not sign and not unit)
        prev = toks[-1] if toks else None
        if (isinstance(prev, _Num) and prev.mergeable and cur.kind == "num" and not cur.sign
                and cur.start == s and not grouped and len(int_digits) == 3
                and s - prev.end == 1 and n[prev.end] in SPACE_GROUPERS):
            toks[-1] = _Num("num", "", prev.int_digits + int_digits, frac, "", unit, prev.start, end, s,
                            frac is None and not unit)
        else:
            toks.append(cur)
        consumed = end

    facts: list[FactToken] = list(other_tokens)
    for t in toks:
        if isinstance(t, FactToken):
            facts.append(t)
        else:
            facts.append(FactToken(t.kind, t.canonical(), text[t.start:t.end], t.start, t.end))
    facts.sort(key=lambda t: t.start)
    return facts, words, [(t.start, t.end) for t in facts]


def _split_words(run: str, words: list[str]) -> None:
    start = 0
    for k in range(len(run) + 1):
        if k == len(run) or run[k] in JOINERS:
            piece = run[start:k]
            if piece and any(c.isalpha() for c in piece):
                words.append(piece.casefold())
            start = k + 1


def fact_tokens(text: str, arabizi_words: Collection[str]) -> list[FactToken]:
    return _scan(text, arabizi_words)[0]


def word_tokens(text: str, arabizi_words: Collection[str]) -> list[str]:
    """Letter words (case-folded), with fact tokens, URLs and e-mails removed, Arabizi words kept."""
    return _scan(text, arabizi_words)[1]
