"""dalila_conversation parsing: the surface typed by the visitor is read by code, never by a model.

`read_area` accepts one whole number in ASCII, Arabic-Indic or Extended Arabic-Indic digits, with spaces as
thousand separators and one optional cue (`m2`, `m²`, `متر مربع`, `mètres carrés`). Anything else is `"unclear"`:
several numbers, a decimal, an area in hectares (the unit of the dump is undocumented, so nothing is converted),
zero, or a value above `MAX_REQUESTED_AREA`. A sign glued to the number (a negative or explicitly positive
surface) is unclear: no surface is signed, so the visitor probably meant something else. `str.isdigit` is never
used: it accepts superscripts.
"""
import re
import unicodedata

from modules.dalila_conversation.contract import MAX_REQUESTED_AREA
from modules.language import contract as language

_ASCII = "0-9"
_ARABIC_INDIC = "\u0660-\u0669"
_EXTENDED = "\u06f0-\u06f9"
ALL_DIGITS = f"{_ASCII}{_ARABIC_INDIC}{_EXTENDED}"
_GROUP_SPACES = (" ", "\u00a0", "\u202f", "\u2009")
_NUMBER = re.compile(rf"[{ALL_DIGITS}]+(?:[ \u00a0\u202f\u2009][{ALL_DIGITS}]{{3}})*")
_DECIMAL_MARKS = frozenset(".,٫\u066b")
_SIGNS = frozenset("+-\u2212\u2010\u2011\u2012\u2013\u2014\ufe63\uff0b\uff0d")
_CUES = frozenset({
    "m2", "m²", "م2", "م²", "متر مربع", "مترمربع", "mètres carrés", "metres carres", "mètre carré",
    "metre carre",
})

UNCLEAR = "unclear"


def _plain(digits: str) -> str:
    """The digits of a run without its thousand separators."""
    return "".join(ch for ch in digits if ch not in _GROUP_SPACES)


def _value(run: str) -> int:
    """The integer of a digit run, every digit read by `unicodedata.decimal` (never `str.isdigit`)."""
    return int("".join(str(unicodedata.decimal(ch)) for ch in _plain(run)))


def _words(text: str) -> str:
    """The text with every Unicode space folded to one space and casefolded."""
    for space in _GROUP_SPACES[1:]:
        text = text.replace(space, " ")
    return " ".join(text.split()).casefold()


def read_area(text: str) -> int | None | str:
    """The surface of the text (1 to MAX_REQUESTED_AREA), None when it holds no number, "unclear" otherwise.

    Number words are first written in digits by the language module (#220: a spoken « ألفين متر مربع » arrives as
    words), so the rules below apply to them unchanged."""
    text = language.number_words_to_digits(text)
    # a digit glued to a letter belongs to a word, as in the "2" of "m2" or of "م2"
    matches = [match for match in _NUMBER.finditer(text)
               if not (match.start() > 0 and text[match.start() - 1].isalpha())]
    if not matches:
        return None
    if len(matches) > 1:
        return UNCLEAR
    match = matches[0]
    # a sign glued to the number makes the surface signed: "-5000" or "+5000" is not a surface
    if text[match.start() - 1:match.start()] in _SIGNS:
        return UNCLEAR
    # a decimal mark touching the number makes it a decimal, as in "5,5" or "5.5"
    if text[match.start() - 1:match.start()] in _DECIMAL_MARKS or text[match.end():match.end() + 1] in _DECIMAL_MARKS:
        return UNCLEAR
    tail = _words(text[match.end():])
    if tail and tail not in _CUES:
        return UNCLEAR
    value = _value(match.group(0))
    if value < 1 or value > MAX_REQUESTED_AREA:
        return UNCLEAR
    return value
