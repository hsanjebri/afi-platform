"""Procedure and committee at, just below and just above each threshold, for the four article 50 categories.

Today's catalogue holds the thresholds but not whether a bound is inclusive, nor the committee routing, so it answers
« à confirmer ». A catalogue a person has confirmed (built here, invented values) proves the code picks the right
procedure and committee, for both readings of the bounds."""
import re
from decimal import Decimal

import pytest

from modules.proc_preparation.contract import prepare
from modules.proc_preparation.tests.preparation_helpers import (
    ABOVE, BELOW, COMMITTEES, CATEGORIES, confirmed_catalogue, full_input, thresholds,
)

SPEC = {"works": ("works", None), "it_telecom_studies_and_supplies": ("supplies", True),
        "other_supplies_and_services": ("supplies", False), "other_studies": ("studies", False)}
MILLIME = Decimal("0.001")


def cases(category):
    low, high = thresholds()[category]
    return [low - MILLIME, low, low + MILLIME, high - MILLIME, high, high + MILLIME]


def prepared(category, amount):
    nature, it = SPEC[category]
    return prepare(full_input(nature=nature, it=it, estimated_ttc=amount))


def digits_of(amount: Decimal) -> str:
    return format(amount, "f").replace(".", ",")


def test_the_four_categories_are_the_catalogues():
    assert set(thresholds()) == set(CATEGORIES) == set(SPEC)


@pytest.mark.parametrize("category", CATEGORIES)
def test_today_catalogue_says_to_confirm(category):
    low, high = thresholds()[category]
    for amount in cases(category):
        answer = prepared(category, amount)
        kinds = {s.kind: s for s in answer.sentences}
        assert answer.committee is None                                 # no committee routing is held
        assert "to_confirm" in kinds["committee"].flags and "à confirmer" in kinds["committee"].text
        if amount in (low, high):
            assert answer.procedure_outcome == "to_confirm_by_person" and answer.procedure is None
            assert "boundary" in kinds["procedure"].flags
        elif low < amount < high:
            assert answer.procedure_outcome == "procedure" and answer.procedure == "simplified"
        else:
            assert answer.procedure_outcome == "undetermined" and answer.procedure is None
            assert "to_confirm" in kinds["procedure"].flags


@pytest.mark.parametrize("category", CATEGORIES)
def test_the_amount_sentence_holds_the_exact_decimal(category):
    for amount in cases(category):
        text = next(s.text for s in prepared(category, amount).sentences if s.kind == "amount")
        assert digits_of(amount) in re.sub(r"\s", "", text)


def expected(amount, low, high, lower_inclusive, upper_inclusive):
    if amount < low or (amount == low and not lower_inclusive):
        return "below"
    if amount > high or (amount == high and not upper_inclusive):
        return "above"
    return "in"


@pytest.mark.parametrize("lower_inclusive,upper_inclusive", [(True, False), (False, True)])
@pytest.mark.parametrize("category", CATEGORIES)
def test_confirmed_catalogue_picks_procedure_and_committee(category, lower_inclusive, upper_inclusive, tmp_path,
                                                           monkeypatch):
    low, high = thresholds()[category]
    procedures = {"below": BELOW, "in": "simplified", "above": ABOVE}
    with confirmed_catalogue(tmp_path, monkeypatch, lower_inclusive=lower_inclusive, upper_inclusive=upper_inclusive):
        for amount in cases(category):
            where = expected(amount, low, high, lower_inclusive, upper_inclusive)
            answer = prepared(category, amount)
            assert answer.procedure_outcome == "procedure", (amount, where)
            assert answer.procedure == procedures[where], (amount, where)
            assert answer.committee == COMMITTEES[where], (amount, where)
            kinds = {s.kind: s for s in answer.sentences}
            assert "boundary" not in kinds["procedure"].flags
            assert digits_of(amount) in re.sub(r"\s", "", kinds["amount"].text)


def test_confirmed_catalogue_names_the_article_and_version(tmp_path, monkeypatch):
    with confirmed_catalogue(tmp_path, monkeypatch, lower_inclusive=True, upper_inclusive=False):
        answer = prepare(full_input())
        cited = {c.article: c for c in answer.citations}
        assert cited["50"].version == "v1" and cited["50"].rule_status == "active" and cited["50"].label == "legal"
        assert cited["11"].version == "v1" and cited["11"].rule_status == "active"
        procedure = next(s for s in answer.sentences if s.kind == "procedure")
        committee = next(s for s in answer.sentences if s.kind == "committee")
        assert procedure.label == "legal" and "to_confirm" not in procedure.flags
        assert committee.label == "legal" and "to_confirm" not in committee.flags


def test_the_confirmed_catalogue_does_not_leak_into_the_next_test():
    answer = prepare(full_input())
    assert answer.committee is None and answer.citations and all(c.rule_status != "active" for c in answer.citations)
