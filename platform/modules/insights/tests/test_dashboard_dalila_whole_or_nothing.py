"""#293: every Dalila view releases a day's breakdown whole or not at all; the issue's counterexamples."""
from modules.insights import contract as insights
from modules.insights.tests.dalila_dashboard_helpers import (
    D1, D2, DAY_FROM, DAY_TO, SEARCH, TURN, UNMET, all_cells, dashboard, row, use_summary,
)


def test_5_5_4_against_14_by_zone_empty_and_4_not_derivable(monkeypatch):
    """The issue's example: cells 5/5/4 against a total of 14 (three sessions are in two cells at once)."""
    dash = dashboard(monkeypatch, [
        row(D1, UNMET, "all", events=30, sessions=14),
        row(D1, UNMET, "zone_code", "1", events=10, sessions=5),
        row(D1, UNMET, "zone_code", "2", events=10, sessions=5),
        row(D1, UNMET, "zone_code", "3", events=10, sessions=4),
    ])
    assert dash.unmet_demand.by_zone == []
    released = [(c.value, c.n_sessions) for c in all_cells(dash)]
    assert released == [("", 14)]                  # only the total: 14 - nothing released = no cell to subtract


def test_5_5_5_by_zone_released(monkeypatch):
    dash = dashboard(monkeypatch, [row(D1, UNMET, "zone_code", z, sessions=5) for z in "123"])
    assert [(c.value, c.n_sessions) for c in dash.unmet_demand.by_zone] == [("1", 5), ("2", 5), ("3", 5)]


def withheld_and_released(monkeypatch, event, dimension, value_a, value_b, pick):
    held = dashboard(monkeypatch, [row(D1, event, dimension, value_a, sessions=5),
                                   row(D1, event, dimension, value_b, sessions=4)])
    shown = dashboard(monkeypatch, [row(D1, event, dimension, value_a, sessions=5),
                                    row(D1, event, dimension, value_b, sessions=5)])
    assert pick(held) == []
    assert len(pick(shown)) == 2


def test_by_governorate(monkeypatch):
    withheld_and_released(monkeypatch, UNMET, "governorate_id", "10", "11", lambda d: d.unmet_demand.by_governorate)


def test_by_area_band(monkeypatch):
    withheld_and_released(monkeypatch, UNMET, "area_band", "unknown", "1000_4999",
                          lambda d: d.unmet_demand.by_area_band)


def test_by_outcome(monkeypatch):
    withheld_and_released(monkeypatch, UNMET, "outcome", "none_found", "fewer_than_three",
                          lambda d: d.unmet_demand.by_outcome)


def test_sector_trends(monkeypatch):
    withheld_and_released(monkeypatch, SEARCH, "governorate_id", "10", "11", lambda d: d.governorate_trends.cells)


def test_unanswered(monkeypatch):
    # a hidden cell of a failure-free outcome ("question", 4 sessions) withholds the group the view filters from
    held = dashboard(monkeypatch, [row(D1, TURN, "outcome", "restate", sessions=5),
                                   row(D1, TURN, "outcome", "question", sessions=4)])
    assert held.unanswered.by_outcome == []
    shown = dashboard(monkeypatch, [row(D1, TURN, "outcome", "restate", sessions=5),
                                    row(D1, TURN, "outcome", "fallback", sessions=5)])
    assert [c.value for c in shown.unanswered.by_outcome] == ["fallback", "restate"]


def phase_two(monkeypatch, rows):
    use_summary(monkeypatch, rows)
    return insights.dalila_phase_two(DAY_FROM, DAY_TO)


def test_phase_two_step_language_channel(monkeypatch):
    for dimension, a, b, view in [("step", "governorate", "zone", "journey"), ("language", "fr", "ar", "language"),
                                  ("channel", "web", "widget", "channel")]:
        held = phase_two(monkeypatch, [row(D1, TURN, dimension, a, sessions=5), row(D1, TURN, dimension, b, sessions=4)])
        shown = phase_two(monkeypatch, [row(D1, TURN, dimension, a, sessions=5), row(D1, TURN, dimension, b, sessions=5)])
        held_cells, shown_cells = getattr(held, view), getattr(shown, view)
        held_cells = held_cells.cells if hasattr(held_cells, "cells") else held_cells
        shown_cells = shown_cells.cells if hasattr(shown_cells, "cells") else shown_cells
        assert held_cells == [] and len(shown_cells) == 2, dimension


def test_cross_view_trends_vs_unmet_governorate_independent(monkeypatch):
    """Different events: each view decides alone, and neither reveals the other's hidden cell."""
    dash = dashboard(monkeypatch, [
        row(D1, SEARCH, "governorate_id", "10", sessions=5), row(D1, SEARCH, "governorate_id", "11", sessions=5),
        row(D1, UNMET, "governorate_id", "10", sessions=5), row(D1, UNMET, "governorate_id", "11", sessions=4),
    ])
    assert [c.value for c in dash.governorate_trends.cells] == ["10", "11"]
    assert dash.unmet_demand.by_governorate == []


def test_groups_are_judged_per_day(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, UNMET, "zone_code", "1", sessions=5), row(D1, UNMET, "zone_code", "2", sessions=4),
        row(D2, UNMET, "zone_code", "1", sessions=5), row(D2, UNMET, "zone_code", "2", sessions=5),
    ])
    assert [(c.day, c.value) for c in dash.unmet_demand.by_zone] == [(D2, "1"), (D2, "2")]


def test_demand_supply_not_summing_partial_zones(monkeypatch):
    """Zone 2 has 4 sessions on D1: the whole zone breakdown of D1 is withheld, so zone 1's D1 events are not
    counted either; D2 is released whole."""
    from modules.insights.tests.dalila_dashboard_helpers import zone
    dash = dashboard(monkeypatch, [
        row(D1, SEARCH, "zone_code", "1", events=40, sessions=5), row(D1, SEARCH, "zone_code", "2", events=9, sessions=4),
        row(D2, SEARCH, "zone_code", "1", events=7, sessions=5), row(D2, SEARCH, "zone_code", "2", events=3, sessions=5),
    ], zone(1), zone(2))
    by = {r.zone_code: r for r in dash.demand_supply.rows}
    assert (by[1].demand_searches, by[1].released_days) == (7, 1)
    assert (by[2].demand_searches, by[2].released_days) == (3, 1)
