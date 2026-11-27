"""Arabic normalisation: NFKC, no diacritics, no tatweel, letter variants folded."""

import unicodedata

_REMOVED = {cp: None for cp in range(0x064B, 0x0660)}
_REMOVED[0x0670] = None
_REMOVED[0x0640] = None
_FOLDED = {ord(src): dst for src, dst in {
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",
    "ى": "ي", "ی": "ي", "ئ": "ي",
    "ة": "ه",
    "ؤ": "و",
    "ک": "ك",
}.items()}
_TABLE = {**_FOLDED, **_REMOVED}


def normalize_arabic(text: str) -> str:
    return unicodedata.normalize("NFKC", text).translate(_TABLE)
