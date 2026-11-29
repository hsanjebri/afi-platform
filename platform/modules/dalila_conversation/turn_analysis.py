"""Analysis of one typed turn: four closed choices by a local decision model, over redacted text only.

Facts by code, choices by the decision model: the lists and the threshold are written in code, the model only picks a
line. Before every call the exact payload (prompt, text and options) must stay unchanged when redacted again,
otherwise no call is made. A failure stores nothing and is never turned into `unknown`. No text is ever logged.
"""
import logging

from pydantic import ValidationError

from modules.dalila_conversation import analysis_options
from modules.dalila_conversation.contract import (
    ANALYSIS_UNKNOWN, MIN_ANALYSIS_LETTERS, MIN_CONFIDENCE, MAX_TEXT_CHARS, TurnAnalysis,
)
from modules.guards import contract as guards
from modules.inference import contract as inference
from modules.inference.contract import DecideRequest, InferenceError, Message

log = logging.getLogger("dalila_conversation")


def confidence_threshold() -> float:
    """The probability a choice needs to be kept; the single place where the thresholds of #24 plug in."""
    return MIN_CONFIDENCE


def should_analyse(text: str, *, is_button: bool) -> bool:
    if is_button or not isinstance(text, str):
        return False
    return sum(1 for char in text if char.isalpha()) >= MIN_ANALYSIS_LETTERS


def prepare_text(text: str) -> str | None:
    """The text with personal data removed, or None when it cannot be shown to be stable under a second redaction."""
    try:
        once = guards.redact_personal_data(text[:MAX_TEXT_CHARS]).text
        twice = guards.redact_personal_data(once).text
    except Exception as exc:  # noqa: BLE001
        log.warning("analysis redaction failed: %s", type(exc).__name__)
        return None
    return once if once == twice and once.strip() else None


def _payload_is_stable(system: str, text: str, options: list[str]) -> bool:
    assembled = "\n".join([system, text, *options])
    try:
        return guards.redact_personal_data(assembled).text == assembled
    except Exception as exc:  # noqa: BLE001
        log.warning("analysis redaction failed: %s", type(exc).__name__)
        return False


def _decide_one(dimension: str, redacted_text: str) -> str | None:
    """The code of one dimension, `unknown` below the threshold, None when the call could not be made or failed."""
    system = analysis_options.QUESTIONS[dimension]
    options = analysis_options.options_for(dimension)
    if not _payload_is_stable(system, redacted_text, options):
        return None
    try:
        decision = inference.decide(DecideRequest(
            task=analysis_options.TASKS[dimension],
            messages=[Message(role="system", content=system, level="public"),
                      Message(role="user", content=redacted_text, level="confidential")],
            options=options, options_level="public"))
    except (InferenceError, ValidationError) as exc:
        log.info("analysis call failed: %s", type(exc).__name__)
        return None
    code = analysis_options.code_of(dimension, decision.choice)
    if code is None or decision.probabilities.get(decision.choice, 0.0) < confidence_threshold():
        return ANALYSIS_UNKNOWN
    return code


def analyse_turn(redacted_text: str) -> TurnAnalysis | None:
    found: dict[str, str] = {}
    for dimension in analysis_options.DIMENSIONS:
        code = _decide_one(dimension, redacted_text)
        if code is None:
            return None
        found[dimension] = code
    return TurnAnalysis(**found)
