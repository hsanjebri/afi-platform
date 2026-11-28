"""Thousands and millions words multiply the amount exactly; an unclear multiplier asks, it is never read as x1."""
from decimal import Decimal

import pytest

from modules.proc_legal.contract import normalize_article_key
from modules.proc_legal_assistant.parsing import parse
from modules.proc_legal_assistant.tests.test_service import ForbiddenRunner, go


def read(question: str, **kwargs):
    parsed = parse(question, normalize_article_key, **kwargs)
    return parsed.amount, parsed.amount_problem


@pytest.mark.parametrize("question", [
    "travaux de 350 mille DT", "travaux de 350 mille", "travaux de 350 milliers de dinars"])
def test_mille_multiplies_exactly(question):
    value, problem = read(question)
    assert problem is None and value == Decimal("350000") and isinstance(value, Decimal)


@pytest.mark.parametrize("question", ["أشغال بمبلغ 350 ألف دينار", "أشغال بمبلغ ب350 ألف", "أشغال بمبلغ ٣٥٠ ألف",
                                      "أشغال بمبلغ 350 آلاف دينار", "أشغال بمبلغ 350 الف"])
def test_arabic_alf_multiplies_exactly(question):
    assert read(question) == (Decimal("350000"), None)


def test_english_thousand_multiplies_exactly():
    assert read("works of 350 thousand TND", english_amounts=True) == (Decimal("350000"), None)
    assert read("works of 350 thousands", english_amounts=True) == (Decimal("350000"), None)


@pytest.mark.parametrize("word", ["alf", "alef", "alaf", "laf"])
def test_arabizi_alf_multiplies_exactly(word):
    assert read(f"chnowa el procedure b 350 {word} dinar") == (Decimal("350000"), None)


@pytest.mark.parametrize("question", ["travaux 350k", "travaux 350 k DT", "travaux 350 K dinars"])
def test_k_suffix_glued_and_spaced(question):
    assert read(question) == (Decimal("350000"), None)


@pytest.mark.parametrize("question", ["travaux 1,5 million", "travaux 1,5 malyoun", "travaux 1,5 مليون",
                                      "travaux 1,5 millions de dinars", "travaux 1,5 mlayen"])
def test_million_with_decimal_comma(question):
    assert read(question) == (Decimal("1500000"), None)


def test_decimal_millime_thousand():
    assert read("travaux 199,999 mille") == (Decimal("199999"), None)
    assert read("travaux 199,999 mille", amounts_unsure=True) == (None, "amount_ambiguous")


@pytest.mark.parametrize("question", [
    "travaux 1,5 MDT", "travaux 2 MD", "travaux 3 mil", "travaux 1 milliard", "travaux 2 مليار", "travaux 2 bn"])
def test_unclear_multipliers_ask(question):
    assert read(question) == (None, "amount_ambiguous")


@pytest.mark.parametrize("question", ["travaux 350 000 mille", "b 1 500 alf dinar", "works 350 000 thousand"])
def test_grouped_integer_with_multiplier_asks(question):
    assert read(question) == (None, "amount_ambiguous")


def test_dotted_three_digits_with_multiplier_asks():
    assert read("travaux 1.500 mille") == (None, "amount_ambiguous")


@pytest.mark.parametrize("question", ["mille dinars", "alf dinar", "travaux alf dinar", "أشغال ألف دينار"])
def test_bare_multiplier_word_is_not_an_amount(question):
    assert read(question) == (None, None)


@pytest.mark.parametrize("word", ["mille", "milliers", "k", "alf", "alef", "alaf", "laf", "ألف", "آلاف", "thousand"])
def test_multiplier_never_reads_one(word):
    """A thousands word read as x1 would turn 350 000 DT into 350 DT: the procedure would change."""
    value, _ = read(f"travaux 350 {word} DT", english_amounts=True)
    assert value == Decimal("350000") and value != Decimal(350)


@pytest.mark.parametrize("question, expected", [
    ("travaux 200 alf", "200000"), ("travaux 200 mille", "200000"), ("works 0,2 million", "200000"),
    ("أشغال 500 ألف", "500000"), ("travaux 0,5 million", "500000"), ("travaux 500 k", "500000")])
def test_multiplied_amount_on_threshold(question, expected):
    assert read(question) == (Decimal(expected), None)


@pytest.mark.parametrize("question, expected", [
    ("travaux 199,999 mille", "199999"), ("travaux 200,001 mille", "200001"),
    ("travaux 499,999 mille", "499999"), ("travaux 500,001 mille", "500001")])
def test_multiplied_amount_beside_threshold(question, expected):
    assert read(question) == (Decimal(expected), None)


def test_years_and_plain_amounts_unchanged():
    assert read("travaux 350 000 DT en 2026") == (Decimal("350000"), None)
    assert read("travaux de 350000,125 DT") == (Decimal("350000.125"), None)
    assert read("travaux 350 mille DT et 20 mille DT") == (None, "amount_ambiguous")


def test_multiplied_amount_on_bound_flags_boundary():
    """200 000 DT written as '200 mille' is on the works bound: a person confirms, nothing is guessed."""
    answer = go("procédure travaux 200 mille DT")
    assert answer.outcome == "answered" and "procedure" in answer.sections
    procedure = next(s for s in answer.sentences if s.kind == "procedure")
    assert "boundary" in procedure.flags and procedure.rule_id


def test_unclear_multiplier_asks_without_model_call():
    answer = go("procédure travaux 1,5 MDT", runner=ForbiddenRunner())
    assert answer.outcome == "needs_input" and answer.reason == "amount_ambiguous" and not answer.sentences
