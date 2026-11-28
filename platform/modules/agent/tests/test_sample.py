from datetime import date

from modules.agent.sample import days_until, sample_agent


def test_same_day_gives_zero():
    assert days_until(date(2031, 3, 1), date(2031, 3, 1)).days == 0


def test_past_deadline_gives_negative_number():
    assert days_until(date(2031, 2, 20), date(2031, 3, 1)).days == -9


def test_across_a_year_end():
    assert days_until(date(2032, 1, 5), date(2031, 12, 28)).days == 8


def test_across_29_february_of_a_leap_year():
    assert days_until(date(2032, 3, 1), date(2032, 2, 28)).days == 2
    assert days_until(date(2031, 3, 1), date(2031, 2, 28)).days == 1


def test_output_echoes_the_dates():
    result = days_until(date(2031, 4, 17), date(2031, 3, 1))
    assert (result.deadline, result.as_of, result.days) == (date(2031, 4, 17), date(2031, 3, 1), 47)


def test_sample_agent_validates():
    spec = sample_agent()
    assert [r.name for r in spec.routes] == ["delai", "hors_sujet"]
    assert [t.name for t in spec.tools] == ["days_until"]
    assert spec.texts == {}
    assert (spec.route_task, spec.bind_task, spec.draft_task) == (
        "agent.sample_route", "agent.sample_bind", "agent.sample_draft")
