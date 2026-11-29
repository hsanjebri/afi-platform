"""Unmet demand: the search_unmet event alone, split by zone, governorate, surface band and outcome."""
from modules.insights.tests.dalila_dashboard_helpers import D1, D2, SEARCH, TURN, UNMET, dashboard, row


def test_unmet_reads_search_unmet_only(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, UNMET, "all", events=11), row(D1, UNMET, "zone_code", "1", events=11),
        row(D1, SEARCH, "all", events=999), row(D1, SEARCH, "zone_code", "1", events=999),
        row(D1, TURN, "all", events=999), row(D1, TURN, "outcome", "none_found", events=999),
    ])
    un = dash.unmet_demand
    assert [c.n_events for c in un.daily_total] == [11]
    assert [(c.value, c.n_events) for c in un.by_zone] == [("1", 11)]
    assert un.by_outcome == []              # the none_found of a turn is not an unmet search


def test_unmet_split_by_band_and_outcome(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, UNMET, "area_band", "1000_4999", events=6), row(D1, UNMET, "area_band", "unknown", events=2,
                                                               sessions=4),
        row(D1, UNMET, "outcome", "none_found", events=4), row(D1, UNMET, "outcome", "fewer_than_three", events=9),
        row(D1, UNMET, "governorate_id", "10", events=13),
    ])
    un = dash.unmet_demand
    assert [(c.value, c.n_events) for c in un.by_area_band] == [("1000_4999", 6)]       # "unknown" has 4 sessions
    assert [(c.value, c.n_events) for c in un.by_outcome] == [("fewer_than_three", 9), ("none_found", 4)]
    assert [(c.value, c.n_events) for c in un.by_governorate] == [("10", 13)]


def test_unmet_cells_are_ordered_by_day_then_value(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D2, UNMET, "zone_code", "1"), row(D1, UNMET, "zone_code", "3"), row(D1, UNMET, "zone_code", "2"),
    ])
    assert [(c.day, c.value) for c in dash.unmet_demand.by_zone] == [(D1, "2"), (D1, "3"), (D2, "1")]


def test_unmet_daily_total_is_one_cell_per_released_day(monkeypatch):
    dash = dashboard(monkeypatch, [row(D1, UNMET, "all", events=5), row(D2, UNMET, "all", events=3, sessions=4)])
    assert [(c.day, c.n_events) for c in dash.unmet_demand.daily_total] == [(D1, 5)]


def test_window_bounds_are_inclusive(monkeypatch):
    from datetime import timedelta
    inside_first = row(D1, UNMET, "all")
    outside = row(D1 - timedelta(days=1), UNMET, "all")
    dash = dashboard(monkeypatch, [inside_first, outside], day_from=D1, day_to=D1)
    assert [c.day for c in dash.unmet_demand.daily_total] == [D1]
