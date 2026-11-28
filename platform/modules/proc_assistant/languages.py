"""Language resolution for a briefing question: decided by code only, never by a model."""
import logging
from typing import Literal

from pydantic import BaseModel

from modules.language import contract as language
from modules.proc_assistant.contract import ReplyLanguage

log = logging.getLogger("proc_assistant")

_REPLY_LANGUAGE: dict[str, ReplyLanguage] = {
    "fr": "fr", "ar": "ar", "aeb": "aeb", "arq": "ar", "ayl": "ar", "en": "en"}
_AGENT_LANGUAGE: dict[str, Literal["fr", "ar", "en"]] = {"fr": "fr", "en": "en", "ar": "ar", "aeb": "ar"}


class Resolved(BaseModel):
    reply_language: ReplyLanguage
    agent_language: Literal["fr", "ar", "en"]
    question: str  # Arabizi converted to Arabic script; "" when there is no question


def _agent_language(reply_language: ReplyLanguage) -> Literal["fr", "ar", "en"]:
    return _AGENT_LANGUAGE[reply_language]


def resolve(question: str | None, override: ReplyLanguage | None) -> Resolved:
    """The reply language (asked for, else detected by code), the graph language and the question for the graph."""
    text = question or ""
    detection = None
    if text.strip():
        try:
            detection = language.detect(text, level="confidential", use_model=False)
        except Exception as exc:
            log.warning("language detection failed: %s", type(exc).__name__)
    detected = detection.language if detection and detection.language else ""
    if detected == "en" and detection.low_confidence:
        detected = ""  # English is accepted only on a confident detection, else French as before
    reply_language: ReplyLanguage = override or _REPLY_LANGUAGE.get(detected, "fr")
    if detection is not None and (detection.language, detection.script) == ("aeb", "Latn"):
        try:
            text = language.arabizi_to_arabic(text, level="confidential", refine=False).text
        except Exception as exc:
            log.warning("arabizi conversion failed: %s", type(exc).__name__)
    return Resolved(reply_language=reply_language, agent_language=_agent_language(reply_language), question=text)
