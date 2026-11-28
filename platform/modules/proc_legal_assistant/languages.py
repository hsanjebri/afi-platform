"""Which language the legal answer is written in: a confident English question wins, otherwise the screen decides."""
import logging

from modules.language import contract as language

logger = logging.getLogger(__name__)


def question_is_english(question: str) -> bool:
    """True only when code detects English with confidence; any failure means not English."""
    try:
        detection = language.detect(question, level="confidential", use_model=False)
    except Exception as error:
        logger.warning("language detection failed: %s", type(error).__name__)
        return False
    return detection.language == "en" and not detection.low_confidence


def reply_language(chosen: str | None, english: bool, screen: str) -> str:
    """An explicit choice of the person first (`aeb` is answered in Arabic), then confident English, then the screen."""
    if chosen is not None:
        return "ar" if chosen == "aeb" else chosen
    return "en" if english else screen
