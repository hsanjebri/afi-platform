from decimal import Decimal

import pytest

from modules.proc_legal.contract import normalize_article_key
from modules.proc_legal_assistant.nature import detect_it, detect_nature, resolve
from modules.proc_legal_assistant.parsing import TargetRef, parse


def run(question: str, english: bool = False):
    return parse(question, normalize_article_key, english_amounts=english)


@pytest.mark.parametrize("question, targets, amount", [
    ("tender 5000 dinars", [], "5000"),
    ("marché 5000 dinars", [], "5000"),
    ("الصفقة 5000 دينار", [], "5000"),
    ("tender 12 for 5000 TND", [TargetRef(tender=12)], "5000"),
    ("lot 300 TND", [], "300"),
])
def test_currency_number_is_never_a_target(question, targets, amount):
    parsed = run(question)
    assert parsed.targets == targets
    assert parsed.amount == Decimal(amount)


@pytest.mark.parametrize("question, expected, problem", [
    ("1,350,000 TND", "1350000", None),
    ("1.350.000 DT", "1350000", None),
    ("12,350,000 TND", "12350000", None),
    ("1,350,00 TND", None, "amount_ambiguous"),
    ("1234,567,000 TND", None, "amount_ambiguous"),
    ("1 234,567,000 TND", None, "amount_ambiguous"),
    ("1,350,000.500 TND", "1350000.5", None),
    ("350.000 DT", None, "amount_ambiguous"),
])
def test_repeated_groups_are_thousands(question, expected, problem):
    parsed = run(question)
    assert parsed.amount == (Decimal(expected) if expected else None)
    assert parsed.amount_problem == problem


def test_single_comma_group_french_unchanged():
    assert run("350,000 DT").amount == Decimal("350.000")


def test_english_single_comma_is_thousands():
    parsed = run("What procedure applies to a 350,000 TND works contract?", english=True)
    assert parsed.amount == Decimal("350000")
    assert resolve("What procedure applies to a 350,000 TND works contract?").nature == "works"
    assert run("TND 350,000", english=True).amount == Decimal("350000")
    assert run("1234,567 TND", english=True).amount_problem == "amount_ambiguous"
    assert run("1 234,567 TND", english=True).amount_problem == "amount_ambiguous"
    assert run("350,5 TND", english=True).amount_problem == "amount_ambiguous"
    assert run("350.000 TND", english=True).amount_problem == "amount_ambiguous"


def test_english_references():
    assert run("tender number 12 lot 2").targets == [TargetRef(tender=12, lot=2)]
    assert run("calls for tenders no. 7").targets == [TargetRef(tender=7)]
    assert run("article 50").articles == [normalize_article_key("article 50")]
    assert run("art. 50 bis").articles == [normalize_article_key("article 50 bis")]


def test_english_natures():
    assert detect_nature("supply of computer equipment") == "supplies"
    assert detect_it("supply of computer equipment") is True
    assert detect_it("non-IT supplies") is False
    assert detect_it("Does it apply?") is None
    assert detect_nature("consultancy studies") == "studies"
    assert detect_nature("services for the agency") == "services"
