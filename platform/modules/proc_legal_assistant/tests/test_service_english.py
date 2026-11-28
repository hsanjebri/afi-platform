"""The ask flow in English: a confident English question is answered in English; French and Arabic keep the screen."""
from datetime import date

import pytest

from modules.proc_legal import contract as legal
from modules.proc_legal_assistant.models import AskRequest
from modules.proc_legal_assistant.notes import NONE_ROUTE
from modules.proc_legal_assistant.service import ask
from modules.proc_legal_assistant.tests.test_memory import ports_with_tenders
from modules.proc_legal_assistant.tests.test_service import (
    AS_OF, FR_TEXT, ForbiddenRunner, Runner, go, make_ports, reply,
)
from modules.proc_legal_assistant.texts import TEXTS


def _article():
    return legal.ArticleLookup(
        text_id="fictif-decret", article="50", version="v2", effective_date=date(2020, 1, 1), rank="decree",
        label="legal", fictitious=False,
        fr=legal.ArticleText(language="fr", title="Décret fictif", heading="Article", text=FR_TEXT), ar=None)


def _texts():
    return [legal.LegalText(text_id="fictif-decret", rank="decree", versions=[
        legal.LegalVersion(version="v2", effective_date=date(2020, 1, 1), label="legal", fictitious=False,
                           languages={})])]


def versioned_ports():
    return make_ports(list_texts=_texts, get_article=lambda *a, **k: _article())[0]


def test_english_procedure_question():
    answer = go("What procedure applies to a 350,000 TND works contract?", ports=versioned_ports())
    assert answer.outcome == "answered" and answer.language == "en"
    assert "procedure" in answer.sections
    assert answer.citations and answer.citations[0].article and answer.citations[0].version
    text = " ".join(s.text for s in answer.sentences)
    assert "350,000" in text and "TND" in text


def test_english_article_question():
    answer = go("What does article 50 say?", ports=versioned_ports())
    assert answer.outcome == "answered" and answer.language == "en" and answer.sections == ["article"]
    [citation] = answer.citations
    assert citation.article == "50" and citation.version == "v2"
    assert citation.language == "fr" and citation.excerpt == FR_TEXT
    assert TEXTS["remark_excerpt_other_language"]["en"] in answer.remarks


def test_fresh_works_question_without_amount_matches_french():
    english = go("What procedure applies to a works contract?", runner=Runner(reply(NONE_ROUTE)))
    french = go("Quelle procédure pour un marché de travaux ?", runner=Runner(reply(NONE_ROUTE)))
    assert english.language == "en" and french.language == "fr"
    assert (english.outcome, english.reason, english.sections) == (french.outcome, french.reason, french.sections)
    assert [s.kind for s in english.sentences] == [s.kind for s in french.sentences]


@pytest.mark.parametrize("question", ["What does tender 5000 dinars say?", "marché 5000 dinars",
                                      "الصفقة 5000 دينار"])
def test_currency_number_never_answers_about_a_tender(question):
    ports, _ = ports_with_tenders()
    answer = go(question, ports=ports)
    assert "tender" not in answer.sections and answer.reason != "target_unknown"
    assert "5000" not in " ".join(s.text for s in answer.sentences)
    assert "5000" not in (answer.prompt or "")


@pytest.mark.parametrize("question", ["What does tender 5000 dinars say?", "marché 5000 dinars"])
def test_currency_number_leaves_conversation_state_unchanged(question):
    from modules.proc_legal_assistant.tests.test_memory import start, state_of, turn
    cid = start()
    before = state_of(cid)
    answer = turn(question, cid)
    assert "tender" not in answer.sections
    assert state_of(cid) == before


def test_uncertain_question_uses_screen_language():
    answer = go("12", language="ar")
    assert answer.language == "ar"


def test_in_english_cue_wins():
    ports, _ = ports_with_tenders()
    answer = go("Où en est le marché 12 ? in English please", ports=ports, language="fr")
    assert answer.language == "en"


def test_french_question_keeps_decimal_comma():
    answer = go("Travaux à 350000,5 DT, quelle procédure ?", runner=Runner(reply(NONE_ROUTE)))
    assert answer.language == "fr" and answer.outcome == "answered" and "procedure" in answer.sections


def test_french_and_arabic_questions_keep_screen_language():
    assert go("Quelle procédure pour un marché de travaux ?", language="ar").language == "ar"
    assert go("ما هي الإجراءات المتبعة لصفقة أشغال؟", language="fr").language == "fr"


def test_english_question_overrides_screen():
    answer = go("What procedure applies to a works contract?", language="ar")
    assert answer.language == "en"


def test_english_needs_input_prompt_is_english():
    answer = go("Where is tender 99?", runner=ForbiddenRunner())
    assert answer.reason == "target_unknown" and answer.language == "en"
    assert answer.prompt.startswith(TEXTS["needs_target_unknown"]["en"].split("{")[0])


@pytest.mark.parametrize("question", ["procedure for 350,000 TND works", "350,000 TND works"])
def test_low_confidence_language_asks_about_a_single_comma_group(question):
    answer = go(question, runner=ForbiddenRunner())
    assert answer.outcome == "needs_input" and answer.reason == "amount_ambiguous"
    assert not answer.sentences


def test_confident_french_comma_group_keeps_today_reading():
    answer = go("Quelle procédure pour des travaux de 350,000 DT ?", runner=Runner(reply(NONE_ROUTE)))
    assert answer.outcome == "answered" and answer.language == "fr"
    assert "procedure" in answer.sections
    assert "350 DT" in " ".join(s.text for s in answer.sentences)  # read as 350 dinars, not 350 000


def test_english_done_when_question_still_reads_thousands():
    answer = go("What procedure applies to a 350,000 TND works contract?", ports=versioned_ports())
    assert answer.outcome == "answered" and answer.language == "en"


def test_bare_services_names_the_nature_only_in_english():
    english = go("What procedure applies to services for 80,000 TND?", runner=Runner(reply(NONE_ROUTE)))
    assert english.language == "en" and english.outcome == "answered" and "procedure" in english.sections
    nameless = go("Les services concernés pour un montant de 80 000 DT", runner=ForbiddenRunner())
    assert (nameless.language, nameless.outcome, nameless.reason) == ("fr", "needs_input", "nature_unknown")
    it = go("Quelle procédure pour des services informatiques ?", runner=Runner(reply(NONE_ROUTE)))
    assert (it.language, it.outcome, it.sections) == ("fr", "answered", ["search"])


def test_low_confidence_english_falls_back_to_screen_language():
    answer = go("tender", language="ar")
    assert answer.language == "ar"
    assert go("procedure for 350,000 TND works", language="ar", runner=ForbiddenRunner()).language == "ar"


def test_question_is_english_asks_for_confidential_model_free_detection(monkeypatch):
    from modules.language import contract as language
    from modules.proc_legal_assistant.languages import question_is_english
    calls = []
    real = language.detect

    def spy(text, **kwargs):
        calls.append(kwargs)
        return real(text, **kwargs)

    monkeypatch.setattr(language, "detect", spy)
    assert question_is_english("What procedure applies to a works contract?") is True
    assert calls == [{"level": "confidential", "use_model": False}]


def _confident(monkeypatch, code, script):
    from modules.language import contract as language
    monkeypatch.setattr(language, "detect", lambda *a, **k: language.Detection(
        language=code, script=script, confidence=1.0, low_confidence=False, decided_by="code",
        model_status="not_needed", mixed=False))


@pytest.mark.parametrize("code, script", [("aeb", "Arab"), ("ar", "Arab")])
def test_confident_tunisian_and_arabic_keep_the_millime_reading(monkeypatch, code, script):
    _confident(monkeypatch, code, script)
    answer = go("أشغال بقيمة 350,000 دينار", runner=Runner(reply(NONE_ROUTE)))
    assert answer.outcome == "answered" and "procedure" in answer.sections
    assert answer.reason != "amount_ambiguous"


@pytest.mark.parametrize("code", ["de", "tr"])
def test_confident_german_and_turkish_are_unsure_about_the_comma_group(monkeypatch, code):
    _confident(monkeypatch, code, "Latn")
    answer = go("works 350,000 TND", runner=ForbiddenRunner())
    assert answer.outcome == "needs_input" and answer.reason == "amount_ambiguous"
