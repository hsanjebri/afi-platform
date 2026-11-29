"""Automatic checks on a term: the character set on the raw text, then the local guards scan.

The character set runs on the **raw** typed text, before normalization, because normalization can split or join
characters (a phone number or an e-mail would become letters and digits). Anything outside letters, spaces,
apostrophes, hyphens and a few digits inside a word is refused.
"""
from typing import Literal

from modules.dalila_learning.contract import (
    MAX_DIGIT_RUN,
    MAX_TERM_CHARS,
    MAX_TERM_WORDS,
)

_APOSTROPHES = frozenset("'’")
_ARABIC_INDIC = frozenset("٠١٢٣٤٥٦٧٨٩")
_ASCII_DIGITS = frozenset("0123456789")
_DIGITS = _ASCII_DIGITS | _ARABIC_INDIC


def reject_term(text: str) -> Literal["too_long", "charset"] | None:
    """Why a raw term cannot be evidence (`too_long`, `charset`), or None when the character set is fine."""
    if len(text) > MAX_TERM_CHARS:
        return "too_long"
    words = text.split(" ")
    if sum(1 for word in words if word) > MAX_TERM_WORDS:
        return "too_long"
    letters = 0
    run = 0
    for index, ch in enumerate(text):
        if ch.isalpha():
            letters += 1
            run = 0
        elif ch in _DIGITS:
            run += 1
            if run > MAX_DIGIT_RUN:
                return "charset"
            if index == 0 or text[index - 1] == " ":
                return "charset"   # a token starts with a letter: a leading digit is a number, not a word
        elif ch == " " or ch in _APOSTROPHES or ch == "-":
            run = 0
            if ch != " " and (index == 0 or text[index - 1] == " "):
                return "charset"   # a token starts with a letter, not a mark
        else:
            return "charset"
    if letters < 2:
        return "charset"
    return None


def scan_clean(text: str) -> bool:
    """True when the full outbound scan (personal and confidential data) finds nothing. Local: nothing is sent."""
    from modules.guards import contract as guards
    scan = guards.scan_outbound(guards.OutboundScanRequest(
        text=text, task="dalila_learning.capture", model="none", clearance="public", level="public"))
    return scan.allowed and not scan.findings
