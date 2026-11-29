"""Term rules: what a typed word must satisfy before it may be kept. Pure, shared by capture and the night run."""
from __future__ import annotations

import unicodedata

from modules.dalila_learning.contract import (
    MAX_TERM_CHARS, MAX_TERM_DIGITS, MAX_TERM_WORDS, MIN_TERM_CHARS, SCAN_MODEL, SCAN_TASK,
)

ARABIZI_DIGITS = frozenset("235789")
_SEPARATORS = frozenset(" '’-")
_TATWEEL = "ـ"


def _script(ch: str) -> str | None:
    """"latin" or "arabic" for a letter, else None."""
    if not ch.isalpha():
        return None
    name = unicodedata.name(ch, "")
    if name.startswith("LATIN"):
        return "latin"
    if name.startswith("ARABIC"):
        return "arabic"
    return None


def _allowed_mark(ch: str) -> bool:
    """Arabic diacritics and tatweel."""
    if ch == _TATWEEL:
        return True
    return unicodedata.category(ch) == "Mn" and unicodedata.name(ch, "").startswith("ARABIC")


def charset_problem(raw: str) -> str | None:
    """"charset" when the raw text holds anything but letters, spaces, apostrophes, hyphens and Arabizi digits."""
    text = raw.strip(" ")
    word: list[str] = []
    words: list[list[str]] = []
    for ch in text:
        if ch in _SEPARATORS:
            words.append(word)
            word = []
            continue
        if _script(ch) is None and not _allowed_mark(ch) and ch not in ARABIZI_DIGITS:
            return "charset"
        word.append(ch)
    words.append(word)
    for chars in words:
        if any(c in ARABIZI_DIGITS for c in chars) and sum(1 for c in chars if _script(c)) < 2:
            return "charset"
    return None


def normalize_term(text: str) -> str:
    """Fold a typed term. Mirrors dalila_ontology's label normalization (not exported), but keeps digits
    and turns apostrophes and hyphens into spaces."""
    from modules.language.contract import normalize_arabic
    value = unicodedata.normalize("NFKC", text)
    value = normalize_arabic(value).casefold()
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if unicodedata.category(ch) != "Mn")
    value = unicodedata.normalize("NFC", value)
    value = "".join(" " if ch in "'’-" else ch for ch in value)
    return " ".join(value.split())


def bounds_problem(term: str) -> str | None:
    """A reason code when the normalized term is outside its length, word, script or digit bounds."""
    if len(term) < MIN_TERM_CHARS:
        return "too_short"
    if len(term) > MAX_TERM_CHARS:
        return "too_long"
    if len(term.split()) > MAX_TERM_WORDS:
        return "too_many_words"
    scripts = {s for s in (_script(ch) for ch in term) if s}
    if not scripts:
        return "no_script"
    if len(scripts) > 1:
        return "mixed_script"
    digit_positions = [i for i, ch in enumerate(term) if ch.isdigit()]
    if not digit_positions:
        return None
    if scripts == {"arabic"} or len(digit_positions) > MAX_TERM_DIGITS:
        return "digits"
    for i in digit_positions:
        neighbours = term[max(i - 1, 0):i] + term[i + 1:i + 2]
        if not any(_script(c) for c in neighbours):
            return "digits"
    return None


def guards_problem(text: str) -> str | None:
    """The full outbound scan (personal and confidential findings); no egress is recorded."""
    from modules.guards.contract import OutboundScanRequest, scan_outbound
    try:
        scan = scan_outbound(OutboundScanRequest(
            text=text, task=SCAN_TASK, model=SCAN_MODEL, clearance="public", level="public"))
    except Exception:
        return "guards_refused"
    if scan.findings or scan.reasons:
        return "guards_finding"
    return None


def capture_term(raw: str) -> str | None:
    """The normalized term when the typed text may be kept, else None. Never raises, keeps nothing."""
    try:
        if not isinstance(raw, str) or charset_problem(raw) or guards_problem(raw):
            return None
        term = normalize_term(raw)
        if bounds_problem(term) or guards_problem(term):
            return None
        return term
    except Exception:
        return None
