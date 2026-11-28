"""Which language the legal answer is written in: a confident English or Tunisian question wins, otherwise the screen decides."""
import logging

from modules.language import contract as language

logger = logging.getLogger(__name__)


def confident_language(question: str) -> str | None:
    """The language code detects with confidence; None when it is not confident or detection fails."""
    try:
        detection = language.detect(question, level="confidential", use_model=False)
    except Exception as error:
        logger.warning("language detection failed: %s", type(error).__name__)
        return None
    return None if detection.low_confidence else detection.language


def question_is_english(question: str) -> bool:
    """True only when code detects English with confidence; any failure means not English."""
    return confident_language(question) == "en"


def reply_language(chosen: str | None, detected: str | None, screen: str) -> str:
    """The explicit choice of the person first (`aeb` is answered in Arabic), then a confident English question,
    then a confident Tunisian one in any script (answered in Arabic, from the code's Arabic templates), then the screen.

    `detected` is the confident detection of `confident_language`: None when detection is not confident."""
    if chosen is not None:
        return "ar" if chosen == "aeb" else chosen
    if detected == "en":
        return "en"
    return "ar" if detected == "aeb" else screen
