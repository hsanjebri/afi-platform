"""dalila_conversation match: typed text read as one of the offered governorate or zone buttons, exactly.

Tier 1 is the normalized equality with an offered button label (French or Arabic). Tier 2, consulted only when
tier 1 finds nothing, is the normalized equality with a published learned synonym of an offered button. No fuzzy
matching and no model: one match, none, or `AMBIGUOUS` when several offered buttons answer.
"""
import logging
from collections.abc import Callable, Mapping

from modules.dalila_conversation.contract import ChoiceOption, LANGUAGES
from modules.dalila_learning import contract as learning
from modules.dalila_learning.contract import ConceptRef

log = logging.getLogger("dalila_conversation")


class Ambiguous:
    """Several offered buttons answer to the typed text."""

    def __repr__(self) -> str:
        return "AMBIGUOUS"


AMBIGUOUS = Ambiguous()


def _learnable(offered: list[ChoiceOption]) -> list[ChoiceOption]:
    """The offered buttons that name a governorate or a zone; lots, `zone:any` and restart are never matched."""
    return [option for option in offered if ConceptRef.from_choice_key(option.key) is not None]


def _published(synonyms: Callable[[], Mapping[str, ConceptRef]]) -> Mapping[str, ConceptRef]:
    try:
        return synonyms()
    except Exception as exc:
        log.warning("learned synonyms unavailable: %s", type(exc).__name__)
        return {}


def typed_choice(raw_text: str, offered: list[ChoiceOption],
                 synonyms: Callable[[], Mapping[str, ConceptRef]]) -> ChoiceOption | None | Ambiguous:
    """The offered button the typed text names, None when it names none, `AMBIGUOUS` when it names several."""
    options = _learnable(offered)
    if not options:
        return None
    try:
        term = learning.normalize_term(raw_text)
        labels = {option.key: {learning.normalize_term(option.labels[language]) for language in LANGUAGES}
                  for option in options}
    except Exception as exc:
        log.warning("term normalization failed: %s", type(exc).__name__)
        return None
    if not term:
        return None
    hits = [option for option in options if term in labels[option.key]]
    if len(hits) > 1:
        return AMBIGUOUS
    if hits:
        return hits[0]
    concept = _published(synonyms).get(term)
    if concept is None:
        return None
    return next((option for option in options if option.key == concept.key), None)
