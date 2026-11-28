"""Label normalization: one pure function shared by the vocabulary, the build and the lookup."""
from __future__ import annotations

import unicodedata

from modules.language.contract import normalize_arabic


def normalize_label(text: str) -> str:
    """Fold a label so Arabizi, French, English and Arabic spellings compare equal.

    Order matters: NFKC, Arabic folding, casefold, then NFKD with combining marks removed
    (so a precomposed accent is stripped too), NFC, non-alphanumerics to spaces, spaces collapsed.
    """
    value = unicodedata.normalize("NFKC", text)
    value = normalize_arabic(value).casefold()
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if unicodedata.category(ch) != "Mn")
    value = unicodedata.normalize("NFC", value)
    value = "".join(ch if ch.isalnum() else " " for ch in value)
    return " ".join(value.split())
