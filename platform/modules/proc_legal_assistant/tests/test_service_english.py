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
