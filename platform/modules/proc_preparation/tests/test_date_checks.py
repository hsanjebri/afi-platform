"""The two date rules, at their boundaries: the opening is not before today; the delivery comes strictly after the
opening. A date that breaks one is not kept: the state stays as it was and the problem is named."""
from datetime import date, timedelta

import pytest

from modules.proc_preparation import sequence
from modules.proc_preparation.models import PreparationInput

AS_OF = date(2026, 11, 27)


def state(**over) -> PreparationInput:
    return PreparationInput(question="Acquérir des ordinateurs", **over)


def answer(base: PreparationInput, item, text):
    return sequence.apply_answer(base.model_copy(update={"answering": item, "answer": text}), AS_OF)


def test_opening_today_is_accepted():
    new, problem = answer(state(), "planned_opening", "27/11/2026")
    assert problem is None and new.planned_opening == AS_OF


def test_opening_yesterday_is_refused_and_state_unchanged():
    before = state(planned_opening=date(2027, 1, 10))
    new, problem = answer(before, "planned_opening", "26/11/2026")
    assert problem == "date_in_past" and new.planned_opening == date(2027, 1, 10)


def test_delivery_on_the_opening_day_is_refused():
    opening = date(2026, 12, 22)
    new, problem = answer(state(planned_opening=opening), "delivery_date", "22/12/2026")
    assert problem == "delivery_before_opening" and new.delivery_by is None


def test_delivery_the_day_after_the_opening_is_accepted():
    opening = date(2026, 12, 22)
    new, problem = answer(state(planned_opening=opening), "delivery_date", "23/12/2026")
    assert problem is None and new.delivery_by == opening + timedelta(days=1)


def test_delivery_before_today_is_refused_even_without_an_opening():
    new, problem = answer(state(), "delivery_date", "26/11/2026")
    assert problem == "date_in_past" and new.delivery_by is None


def test_an_opening_given_after_the_delivery_is_refused_on_the_opening():
    new, problem = answer(state(delivery_by=date(2026, 12, 22)), "planned_opening", "22/12/2026")
    assert problem == "delivery_before_opening" and new.planned_opening is None


def test_a_date_that_cannot_be_read_is_unreadable_not_in_the_past():
    new, problem = answer(state(), "planned_opening", "31/02/2027")
    assert problem == "unreadable" and new.planned_opening is None


@pytest.mark.parametrize("opening,delivery,expected", [
    (date(2026, 11, 26), None, ("planned_opening", "date_in_past")),
    (date(2026, 11, 27), None, None),
    (date(2026, 12, 22), date(2026, 12, 22), ("delivery_date", "delivery_before_opening")),
    (date(2026, 12, 22), date(2026, 12, 23), None),
    (None, date(2026, 11, 26), ("delivery_date", "date_in_past"))])
def test_date_problem_boundaries(opening, delivery, expected):
    assert sequence.date_problem(state(planned_opening=opening, delivery_by=delivery), AS_OF) == expected
