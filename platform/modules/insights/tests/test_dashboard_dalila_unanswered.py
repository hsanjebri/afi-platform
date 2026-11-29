"""Unanswered questions: restate and fallback turns, as a rate of all turns only when both cells are released."""
import pytest

from modules.insights.tests.dalila_dashboard_helpers import D1, D2, D3, TURN, UNMET, dashboard, row


def one_day(dash):
    (only,) = dash.unanswered.days
    return only


def test_rate_when_both_released(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, TURN, "all", events=10, sessions=6), row(D1, TURN, "outcome", "restate", events=2, sessions=5),
    ])
    day = one_day(dash)
    assert (day.day, day.unanswered, day.turns, day.rate) == (D1, 2, 10, 0.2)


def test_unanswered_sums_restate_and_fallback_of_the_day(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, TURN, "all", events=20, sessions=9),
        row(D1, TURN, "outcome", "restate", events=3, sessions=5),
        row(D1, TURN, "outcome", "fallback", events=2, sessions=5),
    ])
    day = one_day(dash)
    assert (day.unanswered, day.turns, day.rate) == (5, 20, 0.25)
    assert [(c.value, c.n_events) for c in dash.unanswered.by_outcome] == [("fallback", 2), ("restate", 3)]


def test_rate_none_when_turns_hidden(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, TURN, "all", events=10, sessions=4), row(D1, TURN, "outcome", "restate", events=2, sessions=5),
    ])
    day = one_day(dash)
    assert (day.unanswered, day.turns, day.rate) == (2, None, None)


def test_rate_none_when_unanswered_hidden(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, TURN, "all", events=10, sessions=6), row(D1, TURN, "outcome", "restate", events=2, sessions=4),
    ])
    day = one_day(dash)
    assert (day.unanswered, day.turns, day.rate) == (None, 10, None)
    assert dash.unanswered.by_outcome == []


def test_day_with_nothing_released_has_no_entry(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, TURN, "all", sessions=3), row(D2, TURN, "all", events=8, sessions=5),
    ])
    assert [d.day for d in dash.unanswered.days] == [D2]


def test_days_are_ordered(monkeypatch):
    dash = dashboard(monkeypatch, [row(D3, TURN, "all"), row(D1, TURN, "all"), row(D2, TURN, "all")])
    assert [d.day for d in dash.unanswered.days] == [D1, D2, D3]


def test_forgotten_and_question_not_counted_as_unanswered(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, TURN, "all", events=30, sessions=9),
        row(D1, TURN, "outcome", "forgotten", events=7), row(D1, TURN, "outcome", "question", events=15),
        row(D1, TURN, "outcome", "ranked", events=4), row(D1, TURN, "outcome", "none_found", events=1),
    ])
    day = one_day(dash)
    assert day.unanswered is None and day.rate is None and day.turns == 30
    assert dash.unanswered.by_outcome == []


def test_unanswered_reads_turn_completed_only(monkeypatch):
    dash = dashboard(monkeypatch, [row(D1, UNMET, "outcome", "restate", events=50), row(D1, UNMET, "all", events=50)])
    assert dash.unanswered.days == [] and dash.unanswered.by_outcome == []


@pytest.mark.parametrize("unanswered, turns, rate", [(1, 3, 1 / 3), (5, 5, 1.0), (1, 8, 0.125)])
def test_rate_is_the_exact_ratio(monkeypatch, unanswered, turns, rate):
    dash = dashboard(monkeypatch, [
        row(D1, TURN, "all", events=turns), row(D1, TURN, "outcome", "fallback", events=unanswered),
    ])
    assert one_day(dash).rate == rate
