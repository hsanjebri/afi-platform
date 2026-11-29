"""Trends: governorate cells under `governorate_trends`; the sector view is separate and silent without a vocabulary."""
from modules.insights.tests.dalila_dashboard_helpers import D1, D2, SEARCH, UNMET, dashboard, row


def test_governorate_trends_basis(monkeypatch):
    dash = dashboard(monkeypatch, [])
    assert dash.governorate_trends.basis == "governorate"
    assert dash.governorate_trends.model_dump() == {"basis": "governorate", "cells": []}


def test_governorate_cells_per_day_per_governorate(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, SEARCH, "governorate_id", "20", events=5), row(D1, SEARCH, "governorate_id", "10", events=8),
        row(D2, SEARCH, "governorate_id", "10", events=3, sessions=4),            # held: D2 is withheld whole
        row(D2, SEARCH, "governorate_id", "20", events=6),
        row(D1, UNMET, "governorate_id", "10", events=999),                      # another event: not a trend
        row(D1, SEARCH, "zone_code", "1", events=999),                           # another dimension
    ])
    assert [(c.day, c.value, c.n_events) for c in dash.governorate_trends.cells] == [
        (D1, "10", 8), (D1, "20", 5)]


def test_sector_view_keys(monkeypatch):
    dash = dashboard(monkeypatch, [row(D1, SEARCH, "governorate_id", "10")])
    assert set(dash.sector_trends.model_dump()) == {"basis", "sector_captured", "labels", "cells"}
    assert dash.sector_trends.basis == "sector"


def test_sector_not_captured_when_vocabulary_empty(monkeypatch):
    dash = dashboard(monkeypatch, [])
    assert dash.sector_trends.sector_captured is False
    assert dash.sector_trends.labels == [] and dash.sector_trends.cells == []
