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
# a word right after a number that names another unit than the square metre: the surface is not readable as typed
NON_SURFACE_UNITS = frozenset({
    "ha", "hectare", "hectares", "are", "ares", "km", "km2", "km²", "kilometre", "kilometres", "kilomètre",
    "kilomètres", "m", "metre", "metres", "mètre", "mètres", "meter", "meters", "acre", "acres",
    "هكتار", "هكتارات", "هك", "كلم", "كم", "متر", "أمتار", "دونم",
})
_SPACES = "[ \u00a0\u202f\u2009]*"
_WORD = re.compile(rf"{_SPACES}([^\W_]+)")
# a cue may be two words and follow its number with any spaces or none; the longest cue is tried first
_CUE_AFTER = [
    re.compile(_SPACES + r"\s+".join(re.escape(part) for part in cue.split(" ")) + r"(?![^\W_])", re.IGNORECASE)
    for cue in sorted(_CUES, key=len, reverse=True)
]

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


def _cue_end(text: str, end: int) -> int | None:
    """The index just after the cue that follows the number ending at `end`, None when no cue follows."""
    for pattern in _CUE_AFTER:
        found = pattern.match(text, end)
        if found:
            return found.end()
    return None


def find_area(text: str, *, allow_uncued: bool) -> int | None | str:
    """The surface of a sentence (1..MAX_REQUESTED_AREA), None when it holds no usable candidate, UNCLEAR otherwise.

    The caller has already replaced every matched place word by " | " (so a place digit is never an area and never
    groups with the next number). A number followed by a cue (`m2`, `متر مربع`) is cued; a number followed by a
    non-surface unit (hectares, km, ...) makes the area unclear. Without a cued number, an un-cued one is read only
    when `allow_uncued` (the sentence also named a place). Two candidates of the same kind are unclear. The chosen
    run passes `read_area`'s own checks (sign, decimal mark, range) on its own slice."""
    text = language.number_words_to_digits(text)
    cued: list[tuple[int, int]] = []     # (slice start, slice end)
    uncued: list[tuple[int, int]] = []
    for match in _NUMBER.finditer(text):
        start, end = match.start(), match.end()
        unit = _WORD.match(text, end)
        if unit and unit.group(1).casefold() in NON_SURFACE_UNITS and _cue_end(text, end) is None:
            return UNCLEAR
        if start > 0 and text[start - 1].isalpha():
            continue
        cue_end = _cue_end(text, end)
        if cue_end is not None:
            cued.append((max(start - 1, 0), cue_end))
            continue
        if end < len(text) and text[end].isalpha():
            continue
        # one character after the run only when it is a decimal mark (read_area refuses any other tail)
        uncued.append((max(start - 1, 0), end + 1 if text[end:end + 1] in _DECIMAL_MARKS else end))
    if cued:
        candidates = cued
    elif allow_uncued:
        candidates = uncued
    else:
        return None
    if not candidates:
        return None
    if len(candidates) > 1:
        return UNCLEAR
    begin, stop = candidates[0]
    return read_area(text[begin:stop])
