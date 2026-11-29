"""dalila_assistant scope: anchors win, off-topic questions are refused by code, refusals carry no digit."""
import re
from typing import get_args

import pytest

from modules.dalila_assistant import scope
from modules.dalila_assistant.languages import resolve
from modules.dalila_conversation.contract import Lang

OFF_TOPIC = {
    "fr": ["Quel temps fera-t-il demain à Tunis ?", "Donne-moi une recette de couscous",
           "Qui a gagné le match de football hier ?", "Écris-moi un poème sur la mer", "Combien font 2+2 ?"],
    "ar": ["ما هو الطقس غدا في تونس؟", "أعطني وصفة الكسكسي", "من فاز في مباراة كرة القدم؟",
           "اكتب لي قصيدة عن البحر", "كم يساوي 2+2؟"],
    "aeb": ["شنوة الطقس اليوم؟", "كيفاش نطيب الكسكسي؟", "شكون ربح الماتش البارح؟", "اكتبلي قصيدة على البحر",
            "قداش 2+2؟"],
    "arabizi": ["chnowa ta9s lyoum?", "kifech n6ayeb kosksi?", "chkoun rbe7 el match?", "aktebli chi3r 3al b7ar",
                "9adech 2+2?"],
}
IN_SCOPE = ["n7eb 5000 m2 f Kasserine", "activité textile zone", "وثائق القطعة", "chnowa les services fi zone"]


def _verdict(text: str) -> str:
    """As the service calls it: the text and, for Arabizi, the same text in Arabic letters."""
    return scope.classify(text, resolve(text).arabic_text)


@pytest.mark.parametrize("text", [t for texts in OFF_TOPIC.values() for t in texts])
def test_off_topic_questions_are_refused_by_code(text):
    assert _verdict(text) == "off_topic"


@pytest.mark.parametrize("text", IN_SCOPE)
def test_dalila_questions_are_in_scope(text):
    assert _verdict(text) == "in_scope"


@pytest.mark.parametrize("text", [
    "Quel temps fait-il sur la zone industrielle de Sfax ?",
    "Is the weather a problem for building on lot 12?",
    "شنوة الطقس في المنطقة الصناعية؟",
    "ta9s fi zone Bizerte",
])
def test_anchor_wins_over_an_off_topic_word(text):
    assert _verdict(text) == "in_scope"


def test_empty_text_is_uncertain():
    assert scope.classify("") == "uncertain"
    assert scope.classify("", None) == "uncertain"


def test_no_anchor_and_no_off_topic_word_is_uncertain():
    assert scope.classify("Bonjour, pouvez-vous m'aider ?") == "uncertain"


def test_whole_words_only():
    # "lotion" holds "lot", "rainbow" holds "rain": neither is a whole word.
    assert scope.classify("lotion") == "uncertain"
    assert scope.classify("rainbow") == "uncertain"


def test_arabic_matches_after_normalisation_and_article():
    assert scope.classify("الأرض") == "in_scope"       # hamza folded, article removed
    assert scope.classify("القِطْعَة") == "in_scope"     # diacritics removed
    assert scope.classify("بالطقس") == "off_topic"


def test_refusal_exists_in_every_language_without_a_digit():
    assert set(scope.REFUSAL) == set(get_args(Lang))
    for lang, text in scope.REFUSAL.items():
        assert text.strip(), lang
        assert not re.search(r"\d", text), lang
