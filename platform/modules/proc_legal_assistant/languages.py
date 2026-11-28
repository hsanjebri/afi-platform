"""Which language the legal answer is written in: a confident English question wins, otherwise the screen decides."""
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


def reply_language(chosen: str | None, english: bool, screen: str) -> str:
    """An explicit choice of the person first (`aeb` is answered in Arabic), then confident English, then the screen."""
    if chosen is not None:
        return "ar" if chosen == "aeb" else chosen
    return "en" if english else screen
