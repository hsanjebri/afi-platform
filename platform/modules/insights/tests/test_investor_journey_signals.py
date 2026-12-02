"""`investor_journey_signals`: per-day cells of the analysed turns, released whole or not at all (5 sessions a cell)."""
from datetime import date

import pytest

from modules.insights import contract as insights
from modules.insights import dashboard_journey, service
from modules.insights.contract import MIN_SESSIONS, BreakdownRow
from modules.insights.tests.dalila_dashboard_helpers import D1, D2, D3, DAY_FROM, DAY_TO, row, use_summary

EVENT = "dalila_conversation.turn_analysed"


def signals(monkeypatch, rows, day_from=DAY_FROM, day_to=DAY_TO):
    use_summary(monkeypatch, rows)
    return insights.investor_journey_signals(day_from, day_to)


def cell(day, dimension, value, sessions):
    return row(day, EVENT, dimension, value, events=sessions, sessions=sessions)


def test_4_sessions_withholds_the_whole_profile_group(monkeypatch):
    """A 4-session cell hides its whole (day, event, dimension) group: 5 cannot be told apart from the hidden 4."""
    out = signals(monkeypatch, [cell(D1, "profile", "company", 4), cell(D1, "profile", "individual", 5)])
    assert MIN_SESSIONS == 5
    assert out == []
    both = signals(monkeypatch, [cell(D1, "profile", "company", 5), cell(D1, "profile", "individual", 5)])
    assert [(c.day, c.dimension, c.value, c.n_sessions) for c in both] == [
        (D1, "profile", "company", 5), (D1, "profile", "individual", 5)]


def test_floor_per_day_not_summed(monkeypatch):
    out = signals(monkeypatch, [cell(D1, "intent", "browse_lots", 3), cell(D2, "intent", "browse_lots", 3)])
    assert out == []        # 3 + 3 = 6 sessions over two days, but no single day reaches 5
    out = signals(monkeypatch, [cell(D1, "intent", "browse_lots", 5), cell(D2, "intent", "browse_lots", 5)])
    assert [(c.day, c.n_sessions) for c in out] == [(D1, 5), (D2, 5)]    # one cell per day, never 10


def test_same_session_counted_once():
    """The summary counts `count(DISTINCT session_ref)`: the cell of a visitor with 9 turns holds 9 events, 1 session."""
    held = row(D1, EVENT, "stage", "comparing", events=9, sessions=1)
    assert dashboard_journey.build(DAY_FROM, DAY_TO, [held]) == []
    shown = row(D1, EVENT, "stage", "comparing", events=12, sessions=5)
    out = dashboard_journey.build(DAY_FROM, DAY_TO, [shown])
    assert [c.n_sessions for c in out] == [5]        # sessions, not the 12 events


def test_unknown_value_row_shown_as_unknown(monkeypatch):
    out = signals(monkeypatch, [cell(D1, "sentiment", "unknown", 7)])
    assert [(c.dimension, c.value, c.n_sessions) for c in out] == [("sentiment", "unknown", 7)]


def test_range_filter(monkeypatch):
    rows = [cell(D1, "profile", "company", 5), cell(D2, "profile", "company", 6), cell(D3, "profile", "company", 7)]
    out = signals(monkeypatch, rows, D2, D2)
    assert [(c.day, c.n_sessions) for c in out] == [(D2, 6)]
    stray = dashboard_journey.build(D2, D2, rows)      # the module filters too, whatever the read returned
    assert [c.day for c in stray] == [D2]


def test_other_events_groups_and_values_are_not_signals():
    rows = [
        row(D1, "dalila_conversation.turn_completed", "profile", "company", events=9, sessions=9),
        row(D1, EVENT, "all", "", events=9, sessions=9),
        row(D1, EVENT, "profile", "not_a_code", events=9, sessions=9),
        row(D1, EVENT, "profile", "company", events=9, sessions=9),
    ]
    assert [(c.dimension, c.value) for c in dashboard_journey.build(DAY_FROM, DAY_TO, rows)] == [("profile", "company")]


def test_order_is_day_dimension_value(monkeypatch):
    rows = [cell(D2, "profile", "company", 5), cell(D1, "stage", "comparing", 5), cell(D1, "profile", "other", 5),
            cell(D1, "profile", "company", 5), cell(D1, "intent", "other", 5)]
    out = signals(monkeypatch, rows)
    assert [(c.day, c.dimension, c.value) for c in out] == [
        (D1, "profile", "company"), (D1, "profile", "other"), (D1, "intent", "other"), (D1, "stage", "comparing"),
        (D2, "profile", "company")]


def test_window_rules_are_those_of_the_other_views(monkeypatch):
    use_summary(monkeypatch, [])
    with pytest.raises(ValueError):
        insights.investor_journey_signals(date(2026, 11, 5), date(2026, 11, 1))
    with pytest.raises(ValueError):
        insights.investor_journey_signals(date(2025, 1, 1), date(2026, 11, 1))
    assert insights.investor_journey_signals(D1, D1) == []
