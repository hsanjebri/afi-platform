"""Arabizi references (fasl, safka, 9ist) and digits inside Latin words, read by code like their fr/ar twins."""
from decimal import Decimal

import pytest

from modules.proc_conversation.contract import read_cues
from modules.proc_legal.contract import normalize_article_key
from modules.proc_legal_assistant.parsing import TargetRef, parse


def read(question: str, **kwargs):
    return parse(question, normalize_article_key, **kwargs)


def key(text: str) -> str:
    result = normalize_article_key(text)
    assert result
    return result


def test_fasl_gives_article_and_no_amount():
    parsed = read("chnoua ygoul el fasl 50?")
    assert parsed.articles == [key("article 50")]
    assert parsed.amount is None and parsed.amount_problem is None


@pytest.mark.parametrize("question", ["chnoua ygoul fasl 50", "chnoua ygoul l fasl 50", "chnoua ygoul lfasl 50"])
def test_each_article_keyword(question):
    assert read(question).articles == [key("article 50")] and read(question).amount is None


def test_fasl_bis():
    assert read("chnoua ygoul el fasl 50 bis?").articles == [key("article 50 bis")]


def test_safka_and_9ist_give_tender_and_lot():
    parsed = read("win wselt el safka 12 9ist 2?")
    assert parsed.targets == [TargetRef(tender=12, lot=2)]
    assert parsed.amount is None and parsed.amount_problem is None


@pytest.mark.parametrize("word", ["safka", "safqa", "sa9a", "sfa9a"])
def test_each_tender_keyword(word):
    parsed = read(f"win wselt el {word} 12?")
    assert parsed.targets == [TargetRef(tender=12)] and parsed.amount is None


@pytest.mark.parametrize("word", ["9ist", "qist"])
def test_each_lot_keyword(word):
    parsed = read(f"win wselt safka 12 {word} 2?")
    assert parsed.targets == [TargetRef(tender=12, lot=2)] and parsed.amount is None


@pytest.mark.parametrize("question", [
    "chnowa mta3 achghal", "ta3 achghal", "9adeh el procedure", "3la achghal", "7atta lyoum", "9asdi el safka",
    "chnoua el 3ib", "mta3 el 3a9d"])
def test_in_word_digits_are_letters(question):
    parsed = read(question)
    assert parsed.amount is None and parsed.amount_problem is None


def test_in_word_digits_beside_real_amount():
    parsed = read("9adeh el procedure mta3 350 alf dinar")
    assert parsed.amount == Decimal("350000") and parsed.amount_problem is None


@pytest.mark.parametrize("question, expected", [
    ("travaux 350dt", "350"), ("travaux dt350", "350"), ("travaux 350k", "350000"), ("travaux 350 DT", "350"),
    ("travaux tnd350", "350"), ("travaux 350dinars", "350"), ("travaux 350000dt", "350000")])
def test_glued_units_still_amounts(question, expected):
    parsed = read(question)
    assert parsed.amount == Decimal(expected) and parsed.amount_problem is None


@pytest.mark.parametrize("question", ["le 1er lot", "le 2e lot", "la 3eme tranche"])
def test_french_ordinals_not_amounts(question):
    assert read(question).amount is None


@pytest.mark.parametrize("question, articles, targets", [
    ("art. 50", ["article 50"], []), ("article 50 bis", ["article 50 bis"], []), ("AO 12/2", [], [TargetRef(tender=12, lot=2)]),
    ("lot 3", [], [TargetRef(lot=3)]), ("الفصل 50", ["article 50"], []), ("الصفقة 12", [], [TargetRef(tender=12)]),
    ("marché 12 lot 2", [], [TargetRef(tender=12, lot=2)])])
def test_existing_references_unchanged(question, articles, targets):
    parsed = read(question)
    assert parsed.articles == [key(a) for a in articles] and parsed.targets == targets
    assert parsed.amount is None


ARABIZI_QUESTIONS = [
    "chnoua ygoul el fasl 50?", "chnoua ygoul fasl 50 bis", "win wselt el safka 12 9ist 2?", "win wselt safka 12",
    "el safqa 7 9ist 3 chnowa 7alha", "sa9a 15 w el fasl 52", "9ist 2 mta3 el safka 12", "chnowa el procedure mta3 achghal b 350 alf dinar",
    "w el safka 12?", "9asdi el safka 15", "fasl 50 w fasl 51"]


@pytest.mark.parametrize("question", ARABIZI_QUESTIONS)
def test_parse_agrees_with_cues(question):
    """The legal parser and the conversation cues read arabizi references alike: a drift shows here first."""
    parsed, cues = read(question), read_cues(question)
    assert set(parsed.articles) == set(cues.articles)
    assert {t.tender for t in parsed.targets if t.tender is not None} == set(cues.tenders)
    parsed_lots = {t.lot for t in parsed.targets if t.lot is not None}
    assert parsed_lots == ({cues.lot} if cues.lot is not None else set())


@pytest.mark.parametrize("question, tender", [("safka 9999", 9999), ("safka 1", 1), ("safka 10000", None),
                                              ("safka 0", None)])
def test_tender_number_limits(question, tender):
    targets = read(question).targets
    assert targets == ([TargetRef(tender=tender)] if tender else [])


@pytest.mark.parametrize("question, lot", [("9ist 99", 99), ("9ist 1", 1), ("9ist 0", None), ("9ist 999", 999), ("9ist 1000", None)])
def test_lot_number_limits(question, lot):
    targets = read(question).targets
    assert targets == ([TargetRef(lot=lot)] if lot else [])
