"""The gate on tool-route answers in French: a figure or a quote the tool did not return is refused."""
import pytest

from modules.dalila_conversation import gate
from modules.dalila_conversation.tests.grounding_helpers import citation, fact

CODE = "Texte écrit par le code."


def test_a_conforming_text_is_accepted():
    text = "Le lot fait 5000 m² selon la fiche."
    assert gate.answer_gate_problems(text, [fact("5000 m²")], [], "fr") == []
    assert gate.checked_text(text, CODE, [fact("5000 m²")], [], "fr") == (text, True, [])


def test_an_invented_number_is_refused_and_falls_back_to_the_code_text():
    text = "Le lot fait 5001 m² selon la fiche."
    problems = gate.answer_gate_problems(text, [fact("5000 m²")], [], "fr")
    assert "unmatched_digit" in problems
    assert gate.checked_text(text, CODE, [fact("5000 m²")], [], "fr") == (CODE, False, problems)


@pytest.mark.parametrize("other", ["4999", "5001", "500", "50000"])
def test_a_value_next_to_the_fact_is_refused(other):
    assert gate.answer_gate_problems(f"Surface : {other} m²", [fact("5000 m²")], [], "fr")


def test_a_moved_digit_is_refused():
    assert gate.answer_gate_problems("Le lot fait 0005 m².", [fact("5000 m²")], [], "fr")


def test_an_invented_citation_is_refused():
    text = "Selon « le plafond est de moitié » du décret."
    assert "quote_not_cited" in gate.answer_gate_problems(text, [], [citation()], "fr")


def test_a_cited_quote_and_citation_figures_are_accepted():
    text = "Selon « Le plafond est fixé » (page 12, v3)."
    assert gate.answer_gate_problems(text, [], [citation()], "fr") == []


def test_an_invented_page_is_refused():
    assert gate.answer_gate_problems("Voir la page 13.", [], [citation()], "fr")


def test_a_required_fact_missing_is_refused():
    problems = gate.answer_gate_problems("Voici le lot.", [fact("5000 m²", required=True)], [], "fr")
    assert "missing_required_fact" in problems


def test_a_blank_candidate_gives_the_code_text():
    assert gate.checked_text("  ", CODE, [], [], "fr") == (CODE, False, [])
