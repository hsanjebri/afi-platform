import pytest

from modules.proc_conversation.cues import read_cues
from modules.proc_legal.contract import normalize_article_key


@pytest.mark.parametrize("question", [
    "tender 5000 dinars", "the tender 5,000 TND", "TND 12", "350 thousand dinars", "tender 5000 €",
])
def test_currency_number_is_amount_never_reference(question):
    cues = read_cues(question)
    assert cues.has_amount is True
    assert cues.tenders == ()
    assert cues.lot is None
    assert cues.days == ()


def test_tender_and_amount_together():
    cues = read_cues("tender 12 for 5000 TND")
    assert cues.tenders == (12,)
    assert cues.has_amount is True


def test_references():
    assert read_cues("tender 12").tenders == (12,)
    cues = read_cues("tender 12/2")
    assert cues.tenders == (12,) and cues.lot == 2
    assert read_cues("article 50").articles == (normalize_article_key("article 50"),)
    assert read_cues("15 days").days == (15,)
    assert read_cues("15 working days").days == (15,)
    assert read_cues("tender number 12").tenders == (12,)


def test_correction():
    cues = read_cues("No, I meant tender 14")
    assert cues.correction is True and cues.tenders == (14,)
    assert read_cues("Sorry, tender 14").correction is True
    assert read_cues("it is rather tender 14").correction is True
    assert read_cues("No. 12 is late").correction is False
    assert read_cues("No.12 is late").correction is False


def test_anaphora_and_continuation():
    assert read_cues("the same tender").tender_anaphora is True
    assert read_cues("this lot").tender_anaphora is True
    assert read_cues("this article").article_anaphora is True
    assert read_cues("and tender 14?").continuation is True
    cues = read_cues("what about lot 3")
    assert cues.continuation is True and cues.lot == 3


def test_language():
    assert read_cues("answer in English").language == "en"
    assert read_cues("in English ... en français").language == "fr"
    assert read_cues("répondez en anglais").language == "en"


@pytest.mark.parametrize("question", [
    "tender 5000 dinars", "Non, le marché 5000 DT.", "marché 5000 dinars", "الصفقة 5000 دينار",
    "el safka 5000 dt", "lot 300 TND",
])
def test_reference_amount_cue(question):
    assert read_cues(question).reference_amount is True


@pytest.mark.parametrize("question", ["Non, 5000 DT.", "tender 12 for 5000 TND", "tender 12"])
def test_reference_amount_cue_absent(question):
    assert read_cues(question).reference_amount is False


@pytest.mark.parametrize("question", [
    "tender 5000 Tunisian dinars", "tender 5000 in dinars", "tender 5000 (TND)", "tender 5000 tunisian dt",
    "lot 300 Tunisian dinars", "tender 5000 of dinars", "tender dinars in 5000", "tender TND (5000)",
])
def test_currency_after_filler_words_is_an_amount(question):
    cues = read_cues(question)
    assert cues.has_amount is True
    assert cues.tenders == () and cues.lot is None and cues.days == ()
    assert not cues.has_bare


@pytest.mark.parametrize("question, tenders", [
    ("tender 12 for 20 days", (12,)), ("tender 12 and 5000 TND", (12,)), ("tender 12, in dinars 5000", (12,)),
])
def test_filler_window_stops_at_clause_separators(question, tenders):
    assert read_cues(question).tenders == tenders


@pytest.mark.parametrize("question", ["tender 12, done at 40 percent", "tender 12, done at 40 per cent",
                                      "tender 12, done at 40 pct"])
def test_english_percent_word_is_a_percent_never_amount_or_bare(question):
    cues = read_cues(question)
    assert cues.tenders == (12,)
    assert cues.has_percent is True
    assert cues.has_amount is False and cues.has_bare is False
