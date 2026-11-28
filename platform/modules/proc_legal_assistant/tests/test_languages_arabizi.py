"""The reply language: explicit choice, then confident English, then confident Tunisian (answered in Arabic), then the screen."""
import pytest

from modules.language import contract as language
from modules.proc_legal_assistant.languages import reply_language
from modules.proc_legal_assistant.tests.test_service import go

ARABIZI_PROCEDURE = "chnowa el procedure mta3 safka ta3 achghal b 350 alf dinar?"


@pytest.mark.parametrize("chosen, detected, screen, expected", [
    (None, None, "fr", "fr"), (None, None, "ar", "ar"), (None, None, "en", "en"),
    (None, "fr", "ar", "ar"), (None, "ar", "fr", "fr"), (None, "de", "fr", "fr"),
    (None, "en", "fr", "en"), (None, "en", "ar", "en"),
    (None, "aeb", "fr", "ar"), (None, "aeb", "en", "ar"), (None, "aeb", "ar", "ar"),
    ("fr", "aeb", "ar", "fr"), ("fr", "en", "ar", "fr"), ("en", "aeb", "fr", "en"), ("ar", "en", "fr", "ar"),
    ("aeb", None, "fr", "ar"), ("aeb", "en", "fr", "ar"), ("aeb", "fr", "en", "ar"),
])
def test_reply_language_table(chosen, detected, screen, expected):
    assert reply_language(chosen, detected, screen) == expected


def _confident(monkeypatch, code, script):
    monkeypatch.setattr(language, "detect", lambda *a, **k: language.Detection(
        language=code, script=script, confidence=1.0, low_confidence=False, decided_by="code",
        model_status="not_needed", mixed=False))


def test_confident_arabizi_answers_in_arabic(monkeypatch):
    _confident(monkeypatch, "aeb", "Latn")
    answer = go(ARABIZI_PROCEDURE, language="fr")
    assert answer.outcome == "answered" and answer.language == "ar"
    assert "procedure" in answer.sections


def test_confident_arabizi_with_explicit_french_stays_french(monkeypatch):
    _confident(monkeypatch, "aeb", "Latn")
    assert go(f"{ARABIZI_PROCEDURE} en français", language="ar").language == "fr"


def test_short_low_confidence_arabizi_uses_screen():
    """The detector scores this short question at 0.33: low confidence, so the screen language answers."""
    assert language.detect("chnoua ygoul el fasl 50?", level="confidential", use_model=False).low_confidence
    answer = go("chnoua ygoul el fasl 50?", language="fr")
    assert answer.language == "fr" and answer.sections == ["article"]
    assert not any(s.kind in ("amount", "procedure") for s in answer.sentences)
    assert go("chnoua ygoul el fasl 50?", language="ar").language == "ar"


def test_arabic_script_tunisian_answers_in_arabic():
    question = "شنوة الإجراء متاع أشغال بـ 350 ألف دينار برشا؟"
    detection = language.detect(question, level="confidential", use_model=False)
    assert detection.language == "aeb" and not detection.low_confidence
    answer = go(question, language="fr")
    assert answer.outcome == "answered" and answer.language == "ar" and "procedure" in answer.sections


def test_confident_arabic_and_french_keep_the_screen(monkeypatch):
    _confident(monkeypatch, "ar", "Arab")
    assert go("أشغال بقيمة 350000 دينار", language="fr").language == "fr"
    _confident(monkeypatch, "fr", "Latn")
    assert go("Quelle procédure pour des travaux à 350 000 DT ?", language="ar").language == "ar"
