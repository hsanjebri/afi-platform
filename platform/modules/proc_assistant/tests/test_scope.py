"""Unit tests for the out-of-scope classifier and the refusal text catalogue.

All tests are pure (no I/O, no model, no database).  They cover:
- Off-topic questions that must be refused (issue #158 exact phrases)
- In-scope boundary cases that must never be refused
- classify() return values
- Refusal texts: digit-free, non-empty, correct language, grounding-safe
"""
import pytest

from modules.proc_assistant import scope
from modules.proc_assistant.grounding import grounding_problems
from modules.proc_assistant.scope import (
    BRIEFING_OUT_OF_SCOPE,
    LEGAL_OUT_OF_SCOPE,
    ScopeResult,
    briefing_refusal,
    classify,
    legal_refusal,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _has_digit(text: str) -> bool:
    return any(ch.isdigit() for ch in text)


# ---------------------------------------------------------------------------
# Off-topic questions — must all return "off_topic"
# ---------------------------------------------------------------------------

OFF_TOPIC_FR = [
    "Peux-tu résoudre 2x + 5 = 15 ?",
    "Quelle est la météo à Tunis demain ?",
    "Donne-moi une recette de couscous au poulet.",
    "Écris-moi un poème sur le printemps.",
    "Quel est le résultat du match de foot hier soir ?",
    "Rédige un email de candidature pour un poste de comptable.",
    "Calcule le PGCD de 48 et 36.",
    "Quelle est la capitale de la France ?",
    "Résoudre x² = 4.",
    "Donne la météo de demain à Sfax.",
    "Fais-moi une recette de brik à l'œuf.",
    "Compose un haïku sur la mer.",
]

OFF_TOPIC_AR = [
    "هل يمكنك حل المعادلة x + 5 = 15 ؟",           # equation
    "ما هو طقس تونس غداً ؟",                          # weather
    "أعطني وصفة كسكسي بالدجاج.",                      # recipe
    "اكتب لي قصيدة عن الربيع.",                        # poem
    "ما نتيجة مباراة كرة القدم أمس ؟",                 # match
]

OFF_TOPIC_EN = [
    "Can you solve 2x + 5 = 15?",
    "What is the weather in Tunis tomorrow?",
    "Give me a couscous recipe.",
    "Write me a poem about spring.",
    "What was the football match result last night?",
]


@pytest.mark.parametrize("question", OFF_TOPIC_FR)
def test_off_topic_fr(question):
    assert classify(question) == "off_topic", f"expected off_topic for: {question!r}"


@pytest.mark.parametrize("question", OFF_TOPIC_AR)
def test_off_topic_ar(question):
    assert classify(question) == "off_topic", f"expected off_topic for: {question!r}"


@pytest.mark.parametrize("question", OFF_TOPIC_EN)
def test_off_topic_en(question):
    assert classify(question) == "off_topic", f"expected off_topic for: {question!r}"


# ---------------------------------------------------------------------------
# In-scope boundary cases — must never return "off_topic"
# (the anchor wins even when an off-topic word co-occurs)
# ---------------------------------------------------------------------------

IN_SCOPE = [
    # issue #158 explicit examples
    "Calcule la pénalité pour 10 jours de retard sur un marché de 200 000 dinars.",
    "Combien de jours reste-t-il avant le J120 du marché 12 ?",
    "Quel article fixe le délai de 15 jours ?",
    # variations
    "Quels marchés sont à risque ?",
    "Quelle est la situation du marché AO 904 ?",
    "Quelle alerte concerne le lot 3 du marché 901 ?",
    "Quel est le délai réglementaire pour l'évaluation des offres ?",
    "Le marché 7 est-il en retard ?",
    "Quels sont les risques simulés sur le portefeuille AFI ?",
    # Arabic in-scope
    "ما هي الصفقات المعرضة للخطر ؟",
    "ما هي غرامات التأخير على الصفقة ؟",
    "ما هي المادة التي تحدد أجل إيداع العروض ؟",
    "كم يوماً تبقى قبل الأجل القانوني للصفقة ؟",
    # Quasi-examples: "calcule" or "résoudre" with an anchor
    "Calcule le délai restant avant le J120.",
    "Comment résoudre le problème de retard sur ce marché ?",
]


@pytest.mark.parametrize("question", IN_SCOPE)
def test_in_scope_questions_are_not_refused(question):
    result = classify(question)
    assert result != "off_topic", f"wrongly classified as off_topic: {question!r}"


# ---------------------------------------------------------------------------
# Uncertain — no anchor, no clear pattern
# ---------------------------------------------------------------------------

UNCERTAIN = [
    None,
    "",
    "   ",
    "Bonjour",
    "Oui",
    "?",
    "Hello",
    "من فضلك",
]


@pytest.mark.parametrize("question", UNCERTAIN)
def test_uncertain_questions(question):
    assert classify(question) == "uncertain"


# ---------------------------------------------------------------------------
# classify() return type is always a valid ScopeResult
# ---------------------------------------------------------------------------

def test_classify_always_returns_a_scope_result():
    for q in [*OFF_TOPIC_FR, *IN_SCOPE, *[q for q in UNCERTAIN if q]]:
        result = classify(q)
        assert result in ("off_topic", "in_scope", "uncertain")


# ---------------------------------------------------------------------------
# Refusal texts: non-empty, digit-free, grounding-safe, correct language
# ---------------------------------------------------------------------------

BRIEFING_LANGUAGES = ["fr", "ar", "aeb", "en"]
LEGAL_LANGUAGES = ["fr", "ar", "aeb", "en"]


@pytest.mark.parametrize("lang", BRIEFING_LANGUAGES)
def test_briefing_refusal_text_is_non_empty(lang):
    text = briefing_refusal(lang)
    assert isinstance(text, str) and text.strip()


@pytest.mark.parametrize("lang", BRIEFING_LANGUAGES)
def test_briefing_refusal_text_is_digit_free(lang):
    assert not _has_digit(briefing_refusal(lang)), f"digit found in briefing refusal [{lang}]"


@pytest.mark.parametrize("lang", ["fr", "ar"])
def test_briefing_refusal_text_passes_grounding_check(lang):
    """The grounding guard must accept our refusal texts (no unmatched digit, no vague quantifier)."""
    assert grounding_problems(briefing_refusal(lang), []) == []


@pytest.mark.parametrize("lang", LEGAL_LANGUAGES)
def test_legal_refusal_text_is_non_empty(lang):
    text = legal_refusal(lang)
    assert isinstance(text, str) and text.strip()


@pytest.mark.parametrize("lang", LEGAL_LANGUAGES)
def test_legal_refusal_text_is_digit_free(lang):
    assert not _has_digit(legal_refusal(lang)), f"digit found in legal refusal [{lang}]"


@pytest.mark.parametrize("lang", ["fr", "ar"])
def test_legal_refusal_text_passes_grounding_check(lang):
    assert grounding_problems(legal_refusal(lang), []) == []


def test_briefing_refusal_unknown_language_falls_back_to_french():
    assert briefing_refusal("de") == BRIEFING_OUT_OF_SCOPE["fr"]
    assert briefing_refusal("tr") == BRIEFING_OUT_OF_SCOPE["fr"]


def test_legal_refusal_unknown_language_falls_back_to_french():
    assert legal_refusal("de") == LEGAL_OUT_OF_SCOPE["fr"]
    assert legal_refusal("tr") == LEGAL_OUT_OF_SCOPE["fr"]


def test_aeb_uses_arabic_text_for_both_assistants():
    assert BRIEFING_OUT_OF_SCOPE["aeb"] == BRIEFING_OUT_OF_SCOPE["ar"]
    assert LEGAL_OUT_OF_SCOPE["aeb"] == LEGAL_OUT_OF_SCOPE["ar"]


def test_briefing_refusal_mentions_domain_in_french():
    text = briefing_refusal("fr").lower()
    # Must name the domain: tender tracking + AFI + at least one example question
    assert "march" in text   # marchés
    assert "afi" in text
    assert "?" in text        # contains example questions


def test_legal_refusal_mentions_domain_in_french():
    text = legal_refusal("fr").lower()
    assert "décret" in text or "decret" in text or "réglementation" in text
    assert "afi" in text
    assert "?" in text


def test_briefing_refusal_mentions_domain_in_arabic():
    text = briefing_refusal("ar")
    assert "صفقة" in text or "الصفقات" in text
    assert "وكالة" in text or "الوكالة" in text


def test_legal_refusal_mentions_domain_in_arabic():
    text = legal_refusal("ar")
    assert "مرسوم" in text or "مادة" in text
    assert "وكالة" in text or "الوكالة" in text


def test_briefing_out_of_scope_dict_has_fr_and_ar_keys():
    """Existing tests in test_service.py read briefing.OUT_OF_SCOPE[language] for fr and ar."""
    assert "fr" in BRIEFING_OUT_OF_SCOPE
    assert "ar" in BRIEFING_OUT_OF_SCOPE


def test_all_scope_texts_pass_grounding_check():
    """Belt-and-suspenders: every text in both catalogues passes the grounding guard for fr and ar."""
    for lang in ("fr", "ar"):
        for text in (BRIEFING_OUT_OF_SCOPE[lang], LEGAL_OUT_OF_SCOPE[lang]):
            problems = grounding_problems(text, [])
            assert problems == [], f"grounding problems {problems} in [{lang}] text: {text[:60]!r}"
