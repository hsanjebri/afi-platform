"""Each item has its own reader: dates, yes/no, skip words, quantity and lots, amount and nature, in fr / ar / en."""
from datetime import date
from decimal import Decimal

import pytest

from modules.proc_preparation import sequence


@pytest.mark.parametrize("text,expected", [
    ("2026-12-22", date(2026, 12, 22)), ("22/12/2026", date(2026, 12, 22)), ("22-12-2026", date(2026, 12, 22)),
    ("22.12.2026", date(2026, 12, 22)), ("٢٢/١٢/٢٠٢٦", date(2026, 12, 22)), ("le 5/1/2027 svp", date(2027, 1, 5)),
    ("31/02/2026", None), ("2026-13-01", None), ("demain", None), ("22/12/26", None)])
def test_read_date(text, expected):
    assert sequence.read_date(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("oui", True), ("Oui.", True), ("yes", True), ("نعم", True), ("ايه", True),
    ("non", False), ("No", False), ("لا", False), ("peut-être", None), ("", None)])
def test_read_yes_no(text, expected):
    assert sequence.read_yes_no(text) is expected


@pytest.mark.parametrize("text", ["je ne sais pas", "Je ne sais pas.", "jsp", "I don't know", "skip", "لا أعرف", "ما نعرفش"])
def test_skip_words(text):
    assert sequence.is_skip(text)


@pytest.mark.parametrize("text", ["non", "لا", "oui", "150 000", "la ligne 12"])
def test_a_plain_no_is_not_a_skip(text):
    assert not sequence.is_skip(text)


@pytest.mark.parametrize("text,expected", [
    ("50 ordinateurs en 2 lots", (50, 2)), ("2 lots", (None, 2)), ("50", (50, None)), ("٥٠ حاسوب في ٣ اقساط", (50, 3)),
    ("un seul lot", (None, 1)), ("50 ordinateurs", (50, None)), ("abc", (None, None)), ("0", (None, None)),
    ("101 lots", (None, None)), ("50 et 60 ordinateurs", (None, None))])
def test_read_quantity_and_lots(text, expected):
    assert sequence.read_quantity_lots(text) == expected


@pytest.mark.parametrize("text,amount,problem", [
    ("150 000 DT", Decimal("150000"), None), ("150000", Decimal("150000"), None),
    ("153 456,789", Decimal("153456.789"), None), ("٥٠٠٠٠٠", Decimal("500000"), None),
    ("0", None, "amount_not_positive"), ("abc", None, "unreadable"), ("50 ordinateurs", None, "unreadable"),
    ("1,5 million", None, "unreadable"), ("150 mille", None, "unreadable"), ("2 millions de dinars", None, "unreadable"),
    ("1,23456", None, "amount_too_precise")])
def test_read_money_is_exact_and_never_guesses_a_magnitude(text, amount, problem):
    assert sequence.read_money(text) == (amount, problem)


@pytest.mark.parametrize("text,expected", [
    ("supplies", "supplies"), ("travaux", "works"), ("Études", "studies"), ("des prestations", "services"),
    ("تزويد", "supplies"), ("أشغال", "works"), ("blabla", None)])
def test_read_nature(text, expected):
    assert sequence.read_nature(text) == expected


def test_english_plural_services_names_the_services_nature():
    assert sequence.read_nature("services", english=True) == "services"


@pytest.mark.parametrize("text,expected", [("oui", True), ("non", False), ("informatique", True),
                                           ("non informatique", False), ("نعم", True)])
def test_read_it_marker(text, expected):
    assert sequence.read_it_marker(text) is expected
