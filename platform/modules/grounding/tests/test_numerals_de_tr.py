"""German and Turkish number words, units and vague quantifiers, read only in their language scope."""

import pytest

from modules.grounding import lexicon
from modules.grounding.numerals import is_number_word, word_problems


@pytest.mark.parametrize(("word", "language"), [
    ("drei", "de"), ("Zwölf", "de"), ("ein", "de"), ("hundert", "de"), ("dritte", "de"),
    ("üç", "tr"), ("bir", "tr"), ("on", "tr"), ("yüz", "tr"), ("üçüncü", "tr"),
])
def test_number_word_found_in_its_language(word, language):
    assert is_number_word(word, language)


@pytest.mark.parametrize("word", ["on", "ein", "bir", "drei", "üç"])
def test_shared_scope_does_not_read_german_or_turkish(word):
    assert not is_number_word(word)


@pytest.mark.parametrize("word", ["on", "ein"])
def test_french_and_english_scopes_ignore_the_collisions(word):
    assert not is_number_word(word, "fr")
    assert not is_number_word(word, "en")


def test_unknown_language_still_refused():
    with pytest.raises(ValueError):
        is_number_word("drei", "ja")
    with pytest.raises(ValueError):
        word_problems("drei", "ja")


@pytest.mark.parametrize(("segment", "language"), [
    ("Drei Grundstücke", "de"), ("Üç parsel", "tr"), ("Es gibt ein Grundstück", "de"), ("Bir parsel var", "tr"),
])
def test_number_word_problem_in_scope(segment, language):
    assert "number_word" in word_problems(segment, language)
    assert "number_word" not in word_problems(segment, "fr")


@pytest.mark.parametrize("unit", ["hektar", "quadratmeter", "monate", "metrekare", "yil", "saat", "prozent"])
def test_unit_words_are_in_the_shared_set(unit):
    assert unit in lexicon.UNIT_WORDS


@pytest.mark.parametrize("segment", ["mehrere Grundstücke", "birkaç parsel", "viele Zonen", "çok parsel"])
def test_vague_quantity(segment):
    assert "vague_quantity" in word_problems(segment)


@pytest.mark.parametrize("segment", ["on the port", "Her zone", "Zone allé", "une manche"])
def test_collision_words_stay_clean(segment):
    assert word_problems(segment) == []
