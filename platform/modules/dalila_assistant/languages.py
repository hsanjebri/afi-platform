"""dalila_assistant languages: the reply language, its script and the grounding language, resolved by code.

Detection runs without a model. Tunisian, Algerian and Libyan derja reply in Arabic; Tunisian written in Latin
letters (Arabizi) replies in Arabic in Latin script, grounded with Arabizi number words. An explicit language
asked by the page wins for the reply language. Any detection failure falls back to French.
"""
import logging
import re
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from modules.dalila_assistant.models import Script
from modules.dalila_conversation.contract import Lang
from modules.dalila_tools.contract import TOOL_LEVEL
from modules.language import contract as language

log = logging.getLogger("dalila_assistant")

GroundingLanguage = Literal["fr", "ar", "en", "de", "tr", "arabizi"]
DEFAULT_LANGUAGE: Lang = "fr"
# An Arabizi word with a digit letter ("9et3a") reads as an identifier token; it is a word, not a new fact.
_ARABIZI_WORD = re.compile(r"^id:(?=[0-9]*[a-z])[a-z0-9]*[235679][a-z0-9]*$", re.IGNORECASE)

_DETECTED: dict[str, Lang] = {
    "fr": "fr", "en": "en", "de": "de", "tr": "tr",
    "ar": "ar", "aeb": "ar", "arq": "ar", "ayl": "ar",
}


class Resolved(BaseModel):
    """The reply language and script; `arabic_text` is the Arabizi text in Arabic letters, else None."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    reply_language: Lang
    script: Script
    grounding_language: GroundingLanguage
    arabic_text: str | None = None


def _detect(text: str) -> tuple[Lang | None, bool]:
    """(detected reply language, is Arabizi); (None, False) on failure or when the text has no letter."""
    try:
        detection = language.detect(text, level=TOOL_LEVEL, use_model=False)
    except Exception as exc:
        log.warning("language detection failed: %s", type(exc).__name__)
        return None, False
    if detection.language is None:
        return None, False
    return _DETECTED.get(detection.language), detection.language == "aeb" and detection.script == "Latn"


def _arabic_letters(text: str) -> str | None:
    try:
        return language.arabizi_to_arabic(text, level=TOOL_LEVEL, refine=False).text
    except Exception as exc:
        log.warning("arabizi conversion failed: %s", type(exc).__name__)
        return None


def resolve(text: str, requested: Lang | None = None) -> Resolved:
    """The reply language (requested wins), its script and grounding language, and the Arabizi text in Arabic."""
    detected, arabizi = _detect(text)
    arabic_text = _arabic_letters(text) if arabizi else None
    reply_language: Lang = requested or detected or DEFAULT_LANGUAGE
    if reply_language == "ar":
        if arabizi:
            return Resolved(reply_language="ar", script="latin", grounding_language="arabizi",
                            arabic_text=arabic_text)
        return Resolved(reply_language="ar", script="arabic", grounding_language="ar", arabic_text=arabic_text)
    return Resolved(reply_language=reply_language, script="latin", grounding_language=reply_language,
                    arabic_text=arabic_text)


def to_arabizi(text: str, facts: Sequence[str] = ()) -> str:
    """An Arabic reply rewritten in Arabizi; the original is kept when the rewrite fails or any fact changes."""
    try:
        rewrite = language.rewrite_reply(text, "aeb", "Latn", source_language="ar", source_script="Arab",
                                         level=TOOL_LEVEL)
        if not rewrite.rewritten or not rewrite.text.strip():
            return text
        before = set(language.fact_tokens(text))
        after = set(language.fact_tokens(rewrite.text))
        needed = before.union(*(language.fact_tokens(fact) for fact in facts))
        if not needed <= after:
            return text
        if any(not _ARABIZI_WORD.match(token) for token in after - before):
            return text
        return rewrite.text
    except Exception as exc:
        log.warning("arabizi rewrite failed: %s", type(exc).__name__)
        return text
