"""Language resolution: asked for, else detected by code only; Arabizi converted before the graph."""
import re

import pytest

from modules.language import contract as language
from modules.proc_assistant import languages
from modules.proc_assistant.languages import Resolved, resolve

FRENCH = "Quels marchés sont à risque cette semaine ?"
ARABIC = "ما هي الصفقات المعرضة للخطر هذا الأسبوع ؟"
TUNISIAN = "شنوا الصفقات اللي فيها خطر برشا"
ARABIZI = "3aslema chnowa 3andi barcha mta3 offre w behi"
ENGLISH = "What tenders are at risk this week?"


def test_french():
    assert resolve(FRENCH, None) == Resolved(reply_language="fr", agent_language="fr", question=FRENCH)


def test_standard_arabic():
    assert resolve(ARABIC, None) == Resolved(reply_language="ar", agent_language="ar", question=ARABIC)


def test_tunisian_in_arabic_script_runs_as_ar_and_is_untouched():
    assert resolve(TUNISIAN, None) == Resolved(reply_language="aeb", agent_language="ar", question=TUNISIAN)


def test_arabizi_is_converted_and_runs_as_ar():
    result = resolve(ARABIZI, None)
    assert (result.reply_language, result.agent_language) == ("aeb", "ar")
    assert result.question != ARABIZI
    assert not re.search(r"[0-9]", result.question)
    assert re.search(r"[؀-ۿ]", result.question)


def test_arabizi_conversion_keeps_tender_number_and_figures_byte_for_byte():
    question = "3aslema chnowa khatar barcha fi marché AO-2026-014 lot A-07 offre 1500 TND 2026-12-31"
    result = resolve(question, None)
    assert result.reply_language == "aeb"
    for fact in ("AO-2026-014", "A-07", "1500", "2026-12-31"):
        assert fact in result.question
    assert sorted(language.fact_tokens(result.question)) == sorted(language.fact_tokens(question))


@pytest.mark.parametrize("question", [
    ENGLISH, "No, I meant tender 14", "Which lots are at risk of expiring?"])
def test_english_question_replies_in_english(question):
    assert resolve(question, None) == Resolved(reply_language="en", agent_language="en", question=question)


def test_low_confidence_english_falls_back_to_french(monkeypatch):
    monkeypatch.setattr(language, "detect", lambda *a, **k: language.Detection(
        language="en", script="Latn", confidence=0.3, low_confidence=True, decided_by="code",
        model_status="not_needed", mixed=False))
    assert resolve("ok", None) == Resolved(reply_language="fr", agent_language="fr", question="ok")


def test_override_en_wins():
    for question in (FRENCH, ARABIC, None):
        result = resolve(question, "en")
        assert (result.reply_language, result.agent_language) == ("en", "en")


def test_number_unclear_has_english():
    from modules.proc_assistant import memory
    assert memory.NUMBER_UNCLEAR["en"].strip()
    assert memory._agent_language("en") == "en"
    assert (memory._agent_language(None), memory._agent_language("fr"), memory._agent_language("aeb")) == (
        "fr", "fr", "ar")


@pytest.mark.parametrize("variety", ["arq", "ayl"])
def test_algerian_and_libyan_map_to_ar(monkeypatch, variety):
    monkeypatch.setattr(language, "detect", lambda *a, **k: language.Detection(
        language=variety, script="Arab", confidence=0.9, low_confidence=False, decided_by="code",
        model_status="not_needed", mixed=False))
    result = resolve(ARABIC, None)
    assert (result.reply_language, result.agent_language) == ("ar", "ar")


@pytest.mark.parametrize("override,agent", [("fr", "fr"), ("ar", "ar"), ("aeb", "ar"), ("en", "en")])
def test_override_wins_over_detection(override, agent):
    result = resolve(ARABIC if override == "fr" else FRENCH, override)
    assert (result.reply_language, result.agent_language) == (override, agent)


def test_override_without_question():
    assert resolve(None, "ar") == Resolved(reply_language="ar", agent_language="ar", question="")


@pytest.mark.parametrize("question", [None, "", "   "])
def test_no_question_gives_french_and_empty_text(question):
    result = resolve(question, None)
    assert (result.reply_language, result.agent_language) == ("fr", "fr")
    assert result.question.strip() == ""


def test_detection_runs_with_model_off_at_confidential_level(monkeypatch):
    calls = []
    real = language.detect

    def spy(text, **kwargs):
        calls.append(kwargs)
        return real(text, **kwargs)

    monkeypatch.setattr(language, "detect", spy)
    resolve(FRENCH, None)
    assert calls == [{"level": "confidential", "use_model": False}]


def test_arabizi_conversion_runs_at_confidential_level_without_refinement(monkeypatch):
    calls = []
    real = language.arabizi_to_arabic

    def spy(text, **kwargs):
        calls.append(kwargs)
        return real(text, **kwargs)

    monkeypatch.setattr(language, "arabizi_to_arabic", spy)
    resolve(ARABIZI, None)
    assert calls == [{"level": "confidential", "refine": False}]


def test_no_detection_when_language_is_asked_for_and_no_question(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("detect must not run without a question")

    monkeypatch.setattr(language, "detect", boom)
    assert resolve(None, "fr").reply_language == "fr"


def test_detection_failure_falls_back_to_french_without_raising(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(language, "detect", boom)
    assert resolve(ARABIC, None) == Resolved(reply_language="fr", agent_language="fr", question=ARABIC)
    assert resolve(ARABIC, "ar").reply_language == "ar"


def test_conversion_failure_keeps_the_question_without_raising(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(language, "arabizi_to_arabic", boom)
    result = resolve(ARABIZI, None)
    assert result == Resolved(reply_language="aeb", agent_language="ar", question=ARABIZI)


def test_module_uses_the_language_contract_only():
    assert languages.language is language
