"""voice speakable: may this exact reply be read aloud? Decided by code, never by a model or the client (#91, 91-15).

A reply is spoken only after the outbound guards scan of the exact text finds nothing at the level the speech
models are cleared for (`internal`), and every number or date in the text is one the system already holds (a known
value). Any doubt is a refusal: the reply is shown on screen with the reason, not spoken (fail closed).
"""
import re
import unicodedata
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from kernel.telemetry import get_logger
from modules.guards import contract as guards

logger = get_logger("voice")

SpeakReason = Literal["empty", "too_long", "no_known_values", "personal_data", "not_allowed", "unknown_figure",
                      "scan_error"]

SPEAK_TASK = "voice.speak"
SPEAK_MODEL = "azure.tts"
SPEAK_LEVEL: guards.DataLevel = "internal"  # the only level the speech models are cleared for
DEFAULT_MAX_CHARS = 600  # the same bound as `VoiceSettings.max_reply_chars`

_NUMBER = re.compile(r"\d+(?:[.,/:\-]\d+)*")


class SpeakDecision(BaseModel):
    """Whether the reply may be spoken; `reason` says why not. The text is never carried here."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    speak: bool
    reason: SpeakReason | None = None


def _canonical(token: str) -> str:
    """ASCII digits, decimal point: so ٣ ٠ and 0,85 compare with 3 0 and 0.85."""
    digits = "".join(str(unicodedata.decimal(ch)) if ch.isdigit() else ch for ch in token)
    return digits.replace(",", ".")


def figures(text: str) -> set[str]:
    """Every number or date in the text, canonical. An empty set means the text carries no figure."""
    return {_canonical(match) for match in _NUMBER.findall(text)}


def decide_speakable(text: str, *, known_values: Sequence[str], max_chars: int = DEFAULT_MAX_CHARS) -> SpeakDecision:
    """Speak only when all of these hold; the first failing check is the reason.

    - the text is not blank and not longer than `max_chars` (n characters pass, n + 1 do not);
    - `known_values` is not empty: with nothing known, nothing is verified, so nothing is spoken;
    - the guards scan of the exact text, at `internal`, finds nothing and does not refuse;
    - every number or date of the text appears in a known value.
    """
    if not text.strip():
        return SpeakDecision(speak=False, reason="empty")
    if len(text) > max_chars:
        return SpeakDecision(speak=False, reason="too_long")
    if not known_values:
        return SpeakDecision(speak=False, reason="no_known_values")
    try:
        scan = guards.scan_outbound(guards.OutboundScanRequest(
            text=text, task=SPEAK_TASK, model=SPEAK_MODEL, clearance=SPEAK_LEVEL, level=SPEAK_LEVEL))
    except Exception as error:  # the class name only: the message may hold text
        logger.warning("speakable scan failed error=%s", type(error).__name__)
        return SpeakDecision(speak=False, reason="scan_error")
    if scan.findings:
        return SpeakDecision(speak=False, reason="personal_data")
    if scan.reasons or not scan.allowed:
        return SpeakDecision(speak=False, reason="not_allowed")
    known: set[str] = set()
    for value in known_values:
        known |= figures(value)
    if not figures(text) <= known:
        return SpeakDecision(speak=False, reason="unknown_figure")
    return SpeakDecision(speak=True)
