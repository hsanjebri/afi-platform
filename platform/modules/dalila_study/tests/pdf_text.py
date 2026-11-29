"""Helpers to check what a rendered PDF says."""
import io
import unicodedata

from pypdf import PdfReader


def extract_text(pdf: bytes) -> str:
    """The text of every page, as pypdf extracts it."""
    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf)).pages)


def normalise(text: str) -> str:
    """Collapse every whitespace run to one space and strip."""
    return " ".join(text.split())


def arabic_share(text: str) -> float:
    """Arabic letters (U+0600 to U+06FF) over all letters."""
    letters = [ch for ch in text if unicodedata.category(ch).startswith("L")]
    if not letters:
        return 0.0
    return sum(1 for ch in letters if "؀" <= ch <= "ۿ") / len(letters)
