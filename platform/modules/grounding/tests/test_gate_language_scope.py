"""The gate reads German and Turkish number words only for `de`/`tr`: French and English replies are unchanged."""

import pytest

from modules.agent.contract import Fact
from modules.grounding.contract import grounding_problems


@pytest.mark.parametrize("text", [
    "Drei passende Grundstücke", "Üç parsel", "On parsel", "Ein Grundstück",
])
def test_scoped_number_words_are_not_read_without_language(text):
    assert "number_word" not in grounding_problems(text, [])


@pytest.mark.parametrize(("text", "language"), [
    ("Drei passende Grundstücke", "de"), ("Üç parsel", "tr"), ("Bir parsel", "tr"), ("Ein Grundstück", "de"),
])
def test_scoped_number_words_are_refused_with_language(text, language):
    assert "number_word" in grounding_problems(text, [], language)


@pytest.mark.parametrize("text", ["On the port side", "Je suis on ne sait où", "Ein ami"])
def test_collision_words_clean_in_french_and_english_scope(text):
    assert "number_word" not in grounding_problems(text, [], "fr")
    assert "number_word" not in grounding_problems(text, [], "en")
    assert "number_word" not in grounding_problems(text, [])


@pytest.mark.parametrize(("unit", "language"), [
    ("Hektar", "de"), ("Quadratmeter", "de"), ("Monate", "de"), ("metrekare", "tr"), ("yıl", "tr"),
])
def test_unit_after_a_fact_value_is_refused(unit, language):
    fact = Fact(token="⟦F1⟧", display="Zone du port : 4 200 m²", kind="span", source="tool", tool="lots_in_zone")
    text = f"Zone du port : 4 200 m²\n {unit}"
    assert "unit_after_value" in grounding_problems(text, [fact])
    assert "unit_after_value" in grounding_problems(text, [fact], language)
