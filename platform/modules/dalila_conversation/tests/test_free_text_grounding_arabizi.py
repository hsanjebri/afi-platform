"""The gate on an answer written for an Arabizi visitor (Latin script, Tunisian): same rules as French."""
from modules.dalila_conversation import gate
from modules.dalila_conversation.tests.grounding_helpers import fact


def test_a_matching_figure_is_accepted():
    assert gate.answer_gate_problems("El lot 5000 m² mawjoud.", [fact("5000 m²")], [], "fr") == []


def test_an_invented_figure_is_refused():
    assert "unmatched_digit" in gate.answer_gate_problems("El lot 3000 m² mawjoud.", [fact("5000 m²")], [], "fr")


def test_a_digit_standing_for_a_letter_is_still_a_digit():
    assert gate.answer_gate_problems("Ya 3ziz, el lot hedha.", [fact("5000 m²")], [], "fr")
