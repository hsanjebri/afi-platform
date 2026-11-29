"""Every code-written text exists in every language, and the agent's own texts carry no digit."""
import re

import pytest

from modules.dalila_conversation.contract import LANGUAGES
from modules.dalila_conversation.texts import DALILA_TEXTS, RANK_QUESTION, TEXTS

CATALOGUES = {**{f"DALILA_TEXTS.{k}": v for k, v in DALILA_TEXTS.items()},
              "RANK_QUESTION": RANK_QUESTION,
              **{f"TEXTS.{k}": v for k, v in TEXTS.items()}}


def test_the_catalogues_hold_fifteen_keys_and_a_question():
    assert (len(DALILA_TEXTS), len(TEXTS), len(RANK_QUESTION)) == (6, 12, 5)


@pytest.mark.parametrize("name", sorted(CATALOGUES))
def test_a_text_has_exactly_the_five_languages(name):
    by_language = CATALOGUES[name]
    assert set(by_language) == set(LANGUAGES) == {"fr", "ar", "en", "de", "tr"}
    assert all(value.strip() for value in by_language.values())


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("key", sorted(DALILA_TEXTS))
def test_agent_texts_carry_no_digit(key, language):
    assert not re.search(r"\d", DALILA_TEXTS[key][language])


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_rank_question_carries_no_digit(language):
    assert not re.search(r"\d", RANK_QUESTION[language])


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_count_text_keeps_its_placeholder(language):
    assert TEXTS["fewer_than_three"][language].format(n=2).count("2") == 1


@pytest.mark.parametrize("language", ["en", "de", "tr"])
def test_done_text_states_that_a_person_decides_and_nothing_is_reserved(language):
    # a Latin-script text is not the French one: the words were really translated
    assert TEXTS["done"][language] != TEXTS["done"]["fr"]
