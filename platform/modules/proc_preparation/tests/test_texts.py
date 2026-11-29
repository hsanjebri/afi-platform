"""The words: every key has fr, ar and en; Arabic holds no Latin letter outside its placeholders; the placeholders
of the three languages agree."""
import re

import pytest

from modules.proc_preparation.texts import ITEM_NAME, TEXTS

PLACEHOLDER = re.compile(r"\{(\w+)\}")
LATIN = re.compile(r"[A-Za-z]")


@pytest.mark.parametrize("key", sorted(TEXTS))
def test_every_key_has_the_three_languages(key):
    assert set(TEXTS[key]) == {"fr", "ar", "en"} and all(TEXTS[key].values())


@pytest.mark.parametrize("key", sorted(TEXTS))
def test_placeholders_agree_across_languages(key):
    found = {lang: set(PLACEHOLDER.findall(text)) for lang, text in TEXTS[key].items()}
    assert found["fr"] == found["ar"] == found["en"]


@pytest.mark.parametrize("key", sorted(TEXTS))
def test_arabic_has_no_latin_letter_outside_placeholders(key):
    assert not LATIN.search(PLACEHOLDER.sub("", TEXTS[key]["ar"]))


@pytest.mark.parametrize("item", sorted(ITEM_NAME))
def test_item_names_have_the_three_languages(item):
    assert set(ITEM_NAME[item]) == {"fr", "ar", "en"}


@pytest.mark.parametrize("item", ["nature", "it_marker", "amount", "quantity_lots", "delivery_date", "planned_opening",
                                  "budget_line", "in_plan"])
def test_every_question_has_a_text(item):
    assert f"q_{item}" in TEXTS


@pytest.mark.parametrize("problem", ["unreadable", "amount_ambiguous", "amount_too_precise", "amount_not_positive",
                                     "date_in_past", "delivery_before_opening"])
def test_every_problem_has_a_text(problem):
    assert f"p_{problem}" in TEXTS
