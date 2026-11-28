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
    assert detect_nature("services for the agency", english=True) == "services"


def unsure(question: str):
    return parse(question, normalize_article_key, amounts_unsure=True)


@pytest.mark.parametrize("question", ["350,000 TND works", "procedure for 350,000 TND works", "350,000 TND"])
def test_unsure_language_single_comma_group_is_ambiguous(question):
    parsed = unsure(question)
    assert parsed.amount is None and parsed.amount_problem == "amount_ambiguous"


def test_unsure_language_leaves_other_readings_alone():
    assert unsure("350000 TND").amount == Decimal("350000")
    assert unsure("350,5 TND").amount == Decimal("350.5")
    assert unsure("1,350,000 TND").amount == Decimal("1350000")
    assert run("350,000 DT").amount == Decimal("350.000")  # confident French: today's reading
    assert run("350,000 TND", english=True).amount == Decimal("350000")


def test_currency_before_the_number_is_an_amount():
    for question in ("dinars 350000", "TND 350000", "dt: 350000"):
        assert run(question).amount == Decimal("350000")
    assert run("dinars 350000").targets == []


def test_bare_services_is_english_only():
    assert detect_nature("services for the agency") is None
    assert detect_nature("services for the agency", english=True) == "services"
    assert detect_nature("Les services concernés pour un montant de 80 000 DT") is None
    assert detect_nature("Quelle procédure pour des services informatiques ?") is None
    assert detect_nature("works and services", english=True) is None
    assert resolve("services for the agency", english=True).nature == "services"
    assert resolve("services for the agency").nature is None
