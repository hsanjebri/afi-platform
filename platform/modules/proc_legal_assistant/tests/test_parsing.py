import ast
from decimal import Decimal
from pathlib import Path

import pytest

import modules.proc_legal_assistant as pkg
from modules.proc_legal_assistant.parsing import TargetRef, parse
from modules.proc_legal.contract import normalize_article_key

WORKS_MAX = Decimal("500000")


def amount(question: str):
    p = parse(question, normalize_article_key)
    return p.amount, p.amount_problem


@pytest.mark.parametrize("question, expected", [
    ("travaux de 350000 DT", "350000"),
    ("travaux de 350 000 DT", "350000"),
    ("travaux de 350 000 DT", "350000"),
    ("travaux de 350 000 DT", "350000"),
    ("travaux de 1 250 000 dinars", "1250000"),
    ("travaux de 350000,5 DT", "350000.5"),
    ("travaux de 350000,50 DT", "350000.50"),
    ("travaux de 350000,125 DT", "350000.125"),
    ("travaux de 350000.5 DT", "350000.5"),
    ("travaux de 350000.25 DT", "350000.25"),
    ("travaux de 350 000,5", "350000.5"),
    ("travaux de 350.000,5 DT", "350000.5"),
    ("travaux de 350000", "350000"),
    ("أشغال بمبلغ ٣٥٠٠٠٠ دينار", "350000"),
    ("أشغال بمبلغ 350000 د.ت", "350000"),
])
def test_amount_forms(question, expected):
    value, problem = amount(question)
    assert problem is None
    assert value == Decimal(expected) and isinstance(value, Decimal)
    assert str(value) == str(Decimal(expected))


def test_amount_strictly_beside_threshold():
    above, _ = amount("travaux de 500000,001 DT")
    below, _ = amount("travaux de 499999,999 DT")
    assert above == WORKS_MAX + Decimal("0.001") and above > WORKS_MAX
    assert below == WORKS_MAX - Decimal("0.001") and below < WORKS_MAX
    assert amount("travaux de 500 000,001 DT")[0] == above
    assert amount("travaux de 500000 DT")[0] == WORKS_MAX


def test_more_than_three_decimals_refused():
    assert amount("travaux de 350000,0001 DT") == (None, "amount_too_precise")
    assert amount("travaux de 350000.1234 DT") == (None, "amount_too_precise")
    assert amount("travaux de 350000,0000 DT") == (None, "amount_too_precise")
    assert amount("travaux de 350.000,1234 DT") == (None, "amount_too_precise")
    assert amount("travaux de 350000,123 DT")[1] is None  # three decimals are accepted


def test_dot_three_digits_ambiguous():
    assert amount("travaux de 350.000 DT") == (None, "amount_ambiguous")
    assert amount("travaux de 1.234.567 DT") == (Decimal("1234567"), None)


def test_marked_amount_preferred():
    assert amount("travaux de 350000 DT pour 3 sites") == (Decimal("350000"), None)
    assert amount("TTC 350000 pour 3 sites")[0] == Decimal("350000")


def test_two_marked_amounts_ambiguous():
    assert amount("entre 100000 DT et 200000 DT") == (None, "amount_ambiguous")


def test_two_unmarked_amounts_ambiguous():
    assert amount("entre 100000 et 200000") == (None, "amount_ambiguous")


def test_year_without_marker_ignored():
    assert amount("travaux en 2026 de 350000") == (Decimal("350000"), None)
    assert amount("travaux en 2026") == (None, None)
    assert amount("travaux de 2026 DT")[0] == Decimal("2026")


def test_no_amount():
    assert amount("quelle procédure pour des travaux ?") == (None, None)


def test_identifiers_with_dashes_are_not_amounts():
    assert amount("décret 2014-1039 travaux de 350000 DT")[0] == Decimal("350000")


@pytest.mark.parametrize("question, ref", [
    ("où en est l'AO 12 ?", TargetRef(tender=12)),
    ("appel d'offres n° 12", TargetRef(tender=12)),
    ("appel d’offres no. 12", TargetRef(tender=12)),
    ("marché 12", TargetRef(tender=12)),
    ("طلب العروض عدد 12", TargetRef(tender=12)),
    ("الصفقة رقم 12", TargetRef(tender=12)),
    ("AO 12.2", TargetRef(tender=12, lot=2)),
    ("AO 12/2", TargetRef(tender=12, lot=2)),
    ("lot 2 de l'AO 12", TargetRef(tender=12, lot=2)),
    ("القسط 2 من طلب العروض عدد 12", TargetRef(tender=12, lot=2)),
])
def test_tender_and_lot_references(question, ref):
    assert parse(question, normalize_article_key).targets == [ref]


def test_lot_alone():
    assert parse("القسط 2", normalize_article_key).targets == [TargetRef(lot=2)]
    assert parse("lot 3", normalize_article_key).targets == [TargetRef(lot=3)]


def test_two_tenders_stay_two_references():
    assert parse("AO 12 et AO 13", normalize_article_key).targets == [TargetRef(tender=12), TargetRef(tender=13)]


def test_lot_not_attached_when_tender_has_another_lot():
    refs = parse("AO 12.2 lot 3", normalize_article_key).targets
    assert TargetRef(tender=12, lot=2) in refs and TargetRef(lot=3) in refs


def test_amount_after_marche_is_not_a_tender():
    p = parse("marché 350000 DT", normalize_article_key)
    assert p.targets == [] and p.amount == Decimal("350000")
    assert parse("marché 12 300 DT", normalize_article_key).targets == []


@pytest.mark.parametrize("question, keys", [
    ("que dit l'article 50 ?", ["50"]),
    ("art. 50 bis", ["50 bis"]),
    ("Article 50", ["50"]),
    ("الفصل 50", ["50"]),
    ("الفصل 50 مكرر", ["50 bis"]),
    ("articles 50 et article 51", ["51"]),
    ("article 50 et article 50", ["50"]),
])
def test_articles(question, keys):
    assert parse(question, normalize_article_key).articles == keys


def test_article_key_comes_from_injected_function():
    seen = []
    parse("article 50 bis", lambda raw: seen.append(raw) or "K")
    assert seen == ["article 50 bis"]
    assert parse("article 50", lambda raw: None).articles == []


def test_reference_digits_are_not_amounts():
    p = parse("AO 12, lot 2, article 50, travaux de 350000 DT", normalize_article_key)
    assert p.amount == Decimal("350000") and p.amount_problem is None
    assert p.targets == [TargetRef(tender=12, lot=2)] and p.articles == ["50"]
    assert parse("AO 12 article 50", normalize_article_key).amount is None


def test_no_float_in_module():
    for path in Path(pkg.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            assert not (isinstance(node, ast.Name) and node.id == "float"), path.name
            assert not (isinstance(node, ast.Constant) and isinstance(node.value, float)), path.name


def test_quantity_is_not_amount():
    from modules.proc_legal_assistant.parsing import read_amount
    for question in ("acquérir 50 ordinateurs", "L'AFI souhaite acquérir 50 ordinateurs. Aide-moi à préparer ce marché.",
                     "شراء 50 حاسوبا", "شراء ٥٠ حاسوب", "acquérir 1 200 pièces", "20 postes de travail"):
        assert read_amount(question) == (None, None), question
        assert amount(question) == (None, None), question


def test_quantity_and_amount():
    from modules.proc_legal_assistant.parsing import read_amount
    assert read_amount("50 ordinateurs pour 150 000 DT") == (Decimal("150000"), None)
    assert amount("50 ordinateurs pour 150 000 DT") == (Decimal("150000"), None)


def test_unmarked_amount_next_to_a_quantity_stays_the_amount():
    from modules.proc_legal_assistant.parsing import read_amount
    assert read_amount("50 ordinateurs, budget 150000") == (Decimal("150000"), None)


def test_marked_number_before_noun_stays_amount():
    from modules.proc_legal_assistant.parsing import read_amount
    assert read_amount("150 000 DT d'ordinateurs") == (Decimal("150000"), None)
    assert read_amount("150000 DT ordinateurs") == (Decimal("150000"), None)  # the mark beats the noun
    assert read_amount("150 000 d'ordinateurs") == (Decimal("150000"), None)


def test_reference_digits_are_not_read_as_amount():
    from modules.proc_legal_assistant.parsing import read_amount
    assert read_amount("lot 2 pour 150 000 DT") == (Decimal("150000"), None)
    assert read_amount("marché 12 pour 150 000") == (Decimal("150000"), None)


def test_read_quantity():
    from modules.proc_legal_assistant.parsing import read_quantity
    assert read_quantity("acquérir 50 ordinateurs") == 50
    assert read_quantity("٥٠ حاسوب") == 50
    assert read_quantity("شراء 50 حاسوبا") == 50
    assert read_quantity("1 200 pièces") == 1200
    assert read_quantity("50 ordinateurs et 20 imprimantes") is None
    assert read_quantity("50 ordinateurs et 50 imprimantes") == 50  # one distinct count
    assert read_quantity("pour 150 000 DT") is None
    assert read_quantity("150 000 DT") is None
