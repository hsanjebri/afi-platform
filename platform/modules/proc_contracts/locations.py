"""Zone, governorate and directorate of a tender (#51). Pure functions, no I/O.

AFI's tracking sheet has no zone or directorate column. The zone and the governorate are written inside
the tender's object ("أشغال تهيئة المنطقة الصناعية <zone> من ولاية <governorate>"), so code reads them as a
*proposal*. A person validates or corrects it (`set_tender_location`); the latest validation wins over the
proposal and survives every re-import. The directorate is in none of AFI's files: it stays empty until a
person sets it. Nothing here guesses.
"""
import re
from dataclasses import dataclass

# "المنطقة الصناعية", "بالمنطقة الصناعية", "المناطق الصناعية", "بالمناطق الصناعية" (tatweel and spacing tolerated)
_ZONE_MARK = re.compile(r"(?:ب?ال)?منا?طق[ةه]?\s+الصناعية\s+")
_GOVERNORATE_MARK = re.compile(r"ولاية\s+")
_STOP_WORDS = {
    "من", "ولاية", "للمرة", "قسط", "القسط", "لإنتاج", "لانتاج", "بعنوان", "لفائدة", "المنطقة", "المناطق",
    "بالمنطقة", "بالمناطق", "وتركيز", "وتجهيز",
}
_MAX_ZONE_WORDS = 4
_MAX_GOVERNORATE_WORDS = 3
_PUNCTUATION = "()،,.;:«»\"'"
# names that start with the letter ب and are not the preposition "in/at" (بني خلاد, بن عروس, بنزرت...)
_KEEPS_LEADING_BA = re.compile(r"^(?:بني|بن|بنزرت|باجة|برج|بئر|بوعرقوب|بوسالم|بومهل)")

MAX_FIELD_CHARS = 120


@dataclass(frozen=True)
class LocationHint:
    zone: str | None
    governorate: str | None


def _words_after(text: str, start: int, limit: int) -> list[str]:
    words: list[str] = []
    for raw in text[start:].split():
        if any(ch in raw for ch in "()"):
            head = raw.split("(")[0].strip(_PUNCTUATION)
            if head:
                words.append(head)
            break
        word = raw.strip(_PUNCTUATION)
        if not word:
            break
        if word in _STOP_WORDS:
            break
        words.append(word)
        if raw[-1] in "،,.;:" or len(words) == limit:
            break
    return words


def _strip_preposition(word: str) -> str:
    """"برأس المرج" -> "رأس المرج", "بالعقبة" -> "العقبة"; "بني خلاد" stays."""
    if word.startswith("بال") and len(word) > 4:
        return word[1:]
    if word.startswith("ب") and len(word) > 2 and not _KEEPS_LEADING_BA.match(word):
        return word[1:]
    return word


def _clean(words: list[str]) -> str | None:
    while words and words[-1] in ("و", "من"):
        words = words[:-1]
    text = " ".join(words).strip()
    return text[:MAX_FIELD_CHARS] or None


def locate(object_text: str | None) -> LocationHint:
    """The zone and governorate named in a tender's object, or None where the text names none."""
    if not object_text:
        return LocationHint(None, None)
    text = re.sub(r"\s+", " ", object_text.replace("ـ", ""))
    zone = None
    for m in _ZONE_MARK.finditer(text):
        words = _words_after(text, m.end(), _MAX_ZONE_WORDS)
        if words:
            words[0] = _strip_preposition(words[0])
            zone = _clean(words)
            break
    governorate = None
    m = _GOVERNORATE_MARK.search(text)
    if m:
        governorate = _clean(_words_after(text, m.end(), _MAX_GOVERNORATE_WORDS))
    return LocationHint(zone, governorate)


def normalise_field(value: str | None) -> str | None:
    """A value a person typed: spaces collapsed, empty -> None. Raises ValueError when too long."""
    if value is None:
        return None
    text = re.sub(r"\s+", " ", value).strip()
    if len(text) > MAX_FIELD_CHARS:
        raise ValueError(f"au plus {MAX_FIELD_CHARS} caractères")
    return text or None
