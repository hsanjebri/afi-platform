"""Text preparation: cleaning, word splitting and the single final redaction every payload to a model goes through."""
import unicodedata
from collections.abc import Callable

from modules.dalila_semantic.contract import MAX_LOOKUPS, MAX_NGRAM_WORDS, MAX_TEXT_CHARS


class PrepFailed(Exception):
    """Text could not be prepared; carries a reason code (`redaction_failed` or `blank`), never the text."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _dropped(char: str) -> bool:
    code = ord(char)
    if 0xD800 <= code <= 0xDFFF:
        return True
    if char in "\t\n":
        return False
    return code < 0x20 or 0x7F <= code <= 0x9F


def clean(text: str) -> str:
    """Remove NUL, the other C0 controls except tab and newline, the C1 controls and unpaired surrogates."""
    return "".join(char for char in text if not _dropped(char))


def words(text: str) -> list[str]:
    """Maximal runs of letters, numbers and combining marks, casefolded; anything else separates words."""
    found: list[str] = []
    current: list[str] = []
    for char in text:
        if unicodedata.category(char)[0] in "LNM":
            current.append(char)
        elif current:
            found.append("".join(current).casefold())
            current = []
    if current:
        found.append("".join(current).casefold())
    return found


def ngrams(word_list: list[str], max_words: int = MAX_NGRAM_WORDS, cap: int = MAX_LOOKUPS) -> tuple[list[str], bool]:
    """N-grams of 1 to `max_words` words, deduplicated in order of first appearance; the flag says more existed."""
    seen: set[str] = set()
    result: list[str] = []
    capped = False
    for start in range(len(word_list)):
        for size in range(1, max_words + 1):
            if start + size > len(word_list):
                break
            gram = " ".join(word_list[start:start + size])
            if gram in seen:
                continue
            if len(result) >= cap:
                capped = True
                continue
            seen.add(gram)
            result.append(gram)
    return result, capped


def _default_redact(text: str) -> str:
    from modules.guards import contract as guards

    return guards.redact_personal_data(text).text


def _redacted(text: str, redact: Callable[[str], str] | None) -> str:
    try:
        redacted = (redact or _default_redact)(clean(text))
    except Exception as exc:
        raise PrepFailed("redaction_failed") from exc
    if not isinstance(redacted, str):
        raise PrepFailed("redaction_failed")
    return clean(redacted)


def prepare_payload(text: str, redact: Callable[[str], str] | None = None) -> str:
    """The final string for a model: clean, redact, clean again. Call it on the exact text after every join.

    Never a replacement by per-piece redaction: two harmless pieces can form a personal value once joined.
    Raises PrepFailed("redaction_failed") when redaction fails and PrepFailed("blank") when nothing is left.
    """
    result = _redacted(text, redact)
    if not result.strip():
        raise PrepFailed("blank")
    return result


def for_model(text: str, redact: Callable[[str], str] | None = None) -> tuple[str, bool]:
    """A visitor text a model may receive: prepared, then cut to MAX_TEXT_CHARS; the flag is True when cut."""
    result = prepare_payload(text, redact)
    if len(result) <= MAX_TEXT_CHARS:
        return result, False
    result = result[:MAX_TEXT_CHARS]
    if not result.strip():
        raise PrepFailed("blank")
    return result, True
