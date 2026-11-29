"""Trends: the sector is not collected, so the view is per governorate and says so."""
from modules.insights.tests.dalila_dashboard_helpers import D1, D2, SEARCH, UNMET, dashboard, row


def test_trends_basis_governorate_and_sector_not_captured(monkeypatch):
    dash = dashboard(monkeypatch, [])
    assert dash.sector_trends.basis == "governorate"
    assert dash.sector_trends.sector_captured is False
    dumped = dash.sector_trends.model_dump()
    assert dumped["sector_captured"] is False and dumped["cells"] == []


def test_trends_cells_per_day_per_governorate(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, SEARCH, "governorate_id", "20", events=5), row(D1, SEARCH, "governorate_id", "10", events=8),
        row(D2, SEARCH, "governorate_id", "10", events=3, sessions=4),            # held: D2 is withheld whole
        row(D2, SEARCH, "governorate_id", "20", events=6),
        row(D1, UNMET, "governorate_id", "10", events=999),                      # another event: not a trend
        row(D1, SEARCH, "zone_code", "1", events=999),                           # another dimension
    ])
    assert [(c.day, c.value, c.n_events) for c in dash.sector_trends.cells] == [
        (D1, "10", 8), (D1, "20", 5)]


def test_trends_no_sector_value_is_ever_derived(monkeypatch):
    dash = dashboard(monkeypatch, [row(D1, SEARCH, "governorate_id", "10")])
    assert set(dash.sector_trends.model_dump()) == {"basis", "sector_captured", "cells"}
