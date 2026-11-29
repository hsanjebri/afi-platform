"""One item per turn, in the fixed order; corrections replace; an unusable answer asks the same item again."""
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.proc_preparation.contract import ORDER, SKIPPABLE, PreparationInput, prepare
from modules.proc_preparation.texts import TEXTS
from modules.proc_preparation.tests.preparation_helpers import AS_OF, ESTIMATE, full_input, turn, walk

NEUTRAL = "Aide-moi à préparer un marché."
ANSWERS = {"nature": "fournitures", "it_marker": "oui", "amount": "150 000 DT", "quantity_lots": "50 ordinateurs en 2 lots",
           "delivery_date": "15/03/2027", "planned_opening": "22/12/2026", "budget_line": "Ligne 12", "in_plan": "non"}


def test_each_item_asked_once_in_order():
    asked, answer = walk(NEUTRAL, ANSWERS)
    assert asked == list(ORDER) and len(set(asked)) == 8
    assert answer.outcome == "prepared"
    s = answer.state
    assert (s.nature, s.it, s.estimated_ttc, s.quantity, s.lots) == ("supplies", True, Decimal("150000"), 50, 2)
    assert (s.delivery_by, s.planned_opening, s.budget_line, s.in_plan) == (
        date(2027, 3, 15), date(2026, 12, 22), "Ligne 12", False)
    assert s.skipped == []


@pytest.mark.parametrize("nature,answer,asked_it", [("works", "travaux", False), ("services", "prestations", False),
                                                    ("supplies", "fournitures", True), ("studies", "études", True)])
def test_it_marker_only_for_supplies_and_studies(nature, answer, asked_it):
    asked, result = walk(NEUTRAL, {**ANSWERS, "nature": answer, "it_marker": "non"})
    assert ("it_marker" in asked) is asked_it and result.state.nature == nature


def test_each_question_says_whether_it_can_be_skipped():
    asked, _ = walk(NEUTRAL, ANSWERS)
    state = PreparationInput(question=NEUTRAL)
    seen = {}
    for item in asked:
        answer = prepare(state)
        seen[answer.question.missing] = answer.question.skippable
        state = turn(answer.state, item, ANSWERS[item]).state
    assert seen == {item: item in SKIPPABLE for item in ORDER}


@pytest.mark.parametrize("item", ["nature", "it_marker", "amount"])
def test_skip_refused_for_what_decides_the_rules(item):
    base = PreparationInput(question=NEUTRAL, nature="supplies" if item != "nature" else None,
                            it=None, estimated_ttc=ESTIMATE if item == "it_marker" else None)
    if item == "nature":
        base = PreparationInput(question=NEUTRAL)
    answer = turn(base, item, "je ne sais pas")
    assert answer.question.missing == item and answer.question.problem == "unreadable"
    assert answer.state.skipped == []
    with pytest.raises(ValidationError):
        PreparationInput(question=NEUTRAL, skipped=[item])


@pytest.mark.parametrize("item", sorted(SKIPPABLE))
def test_skip_accepted_for_the_others_and_the_walk_moves_on(item):
    answers = {**ANSWERS, item: "je ne sais pas"}
    asked, result = walk(NEUTRAL, answers)
    assert asked == list(ORDER) and result.outcome == "prepared" and result.state.skipped == [item]


def test_skipped_items_are_named_in_the_answer():
    _, result = walk(NEUTRAL, {**ANSWERS, "budget_line": "je ne sais pas", "in_plan": "لا أعرف"})
    assert result.state.skipped == ["budget_line", "in_plan"]
    assert any("ligne budgétaire" in s.text and "inscription au plan" in s.text for s in result.sentences)


def test_correction_replaces_value():
    done = prepare(full_input())
    assert done.outcome == "prepared"
    corrected = turn(done.state, "amount", "200 000 DT")
    assert corrected.outcome == "prepared" and corrected.state.estimated_ttc == Decimal("200000")
    again = turn(corrected.state, "budget_line", "Autre ligne")
    assert again.state.budget_line == "Autre ligne" and again.state.estimated_ttc == Decimal("200000")


def test_nature_change_resets_it():
    state = PreparationInput(question=NEUTRAL, nature="supplies", it=True, estimated_ttc=ESTIMATE)
    changed = turn(state, "nature", "études")
    assert changed.state.nature == "studies" and changed.state.it is None
    assert changed.question.missing == "it_marker"


def test_same_nature_answer_keeps_it():
    state = PreparationInput(question=NEUTRAL, nature="supplies", it=True, estimated_ttc=ESTIMATE)
    assert turn(state, "nature", "fournitures").state.it is True


def test_unreadable_answer_reasks_unchanged():
    state = PreparationInput(question=NEUTRAL, nature="supplies", it=True)
    answer = turn(state, "amount", "beaucoup")
    assert answer.question.missing == "amount" and answer.question.problem == "unreadable"
    assert answer.question.problem_text == TEXTS["p_unreadable"]["fr"]
    assert answer.state == state.model_copy(update={"answering": None, "answer": None})


@pytest.mark.parametrize("text,problem", [("0", "amount_not_positive"), ("1,23456", "amount_too_precise"),
                                          ("1,5 million", "unreadable"), ("50 ordinateurs", "unreadable")])
def test_amount_problem_reasks_with_problem(text, problem):
    state = PreparationInput(question=NEUTRAL, nature="supplies", it=True)
    answer = turn(state, "amount", text)
    assert answer.question.missing == "amount" and answer.question.problem == problem
    assert answer.question.problem_text == TEXTS[f"p_{problem}"]["fr"] and answer.state.estimated_ttc is None


def test_a_partial_answer_for_quantity_and_lots_asks_for_what_is_left():
    state = PreparationInput(question=NEUTRAL, nature="supplies", it=True, estimated_ttc=ESTIMATE)
    first = turn(state, "quantity_lots", "50")
    assert first.state.quantity == 50 and first.state.lots is None
    assert first.question.missing == "quantity_lots" and first.question.prompt == TEXTS["q_lots_only"]["fr"]
    second = turn(first.state, "quantity_lots", "2 lots")
    assert (second.state.quantity, second.state.lots) == (50, 2) and second.question.missing == "delivery_date"


def test_a_date_in_the_input_that_breaks_a_rule_is_cleared_and_asked_again():
    answer = prepare(full_input(planned_opening=date(2026, 11, 26)), as_of=AS_OF)
    assert answer.outcome == "needs_input" and answer.question.missing == "planned_opening"
    assert answer.question.problem == "date_in_past" and answer.state.planned_opening is None


def test_a_skip_is_dropped_once_the_item_is_given():
    answer = prepare(full_input(skipped=["budget_line"]))
    assert answer.state.skipped == []


def test_the_answer_and_the_item_it_answers_go_together():
    with pytest.raises(ValidationError):
        PreparationInput(question=NEUTRAL, answer="oui")


def test_choice_values_of_the_nature_question_are_readable_back():
    first = prepare(PreparationInput(question=NEUTRAL))
    assert first.question.missing == "nature"
    for choice in first.question.choices:
        assert turn(first.state, "nature", choice.value).state.nature == choice.value


def test_choice_values_of_yes_no_questions_are_readable_back():
    state = PreparationInput(question=NEUTRAL, nature="supplies")
    question = prepare(state).question
    assert question.missing == "it_marker" and [c.value for c in question.choices] == ["yes", "no"]
    assert turn(state, "it_marker", "yes").state.it is True and turn(state, "it_marker", "no").state.it is False
