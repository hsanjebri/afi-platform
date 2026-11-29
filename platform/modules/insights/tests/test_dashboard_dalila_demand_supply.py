"""Demand against supply per zone: supply from dalila_tools, demand from released search cells only."""
from types import SimpleNamespace

from modules.insights import dashboard_dalila
from modules.insights.tests.dalila_dashboard_helpers import (
    D1, D2, D3, SEARCH, UNMET, dashboard, row, zone,
)


def only(dash, code):
    return next(r for r in dash.demand_supply.rows if r.zone_code == code)


def test_supply_from_group_lots(monkeypatch):
    dash = dashboard(monkeypatch, [], zone(1, lots=4, area=20000, missing=1), zone(2, lots=2, area=9000))
    assert [(r.zone_code, r.supply_lots, r.supply_area_m2, r.supply_area_missing) for r in dash.demand_supply.rows] \
        == [(1, 4, 20000, 1), (2, 2, 9000, 0)]
    assert dash.demand_supply.supply_basis == "all_lots_state_uninterpreted"


def test_zone_with_supply_no_released_demand_is_none_not_zero(monkeypatch):
    dash = dashboard(monkeypatch, [row(D1, SEARCH, "zone_code", "1", events=7, sessions=5)], zone(1), zone(2))
    assert only(dash, 1).demand_searches == 7
    assert only(dash, 2).demand_searches is None and only(dash, 2).released_days == 0


def test_demand_sums_released_days_only(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, SEARCH, "zone_code", "1", events=7, sessions=5),
        row(D2, SEARCH, "zone_code", "1", events=100, sessions=4),     # held: its 100 events must not appear
        row(D3, SEARCH, "zone_code", "1", events=5, sessions=9),
    ])
    assert only(dash, 1).demand_searches == 12


def test_demand_at_the_threshold_boundary(monkeypatch):
    held = dashboard(monkeypatch, [row(D1, SEARCH, "zone_code", "1", events=50, sessions=4)])
    shown = dashboard(monkeypatch, [row(D1, SEARCH, "zone_code", "1", events=50, sessions=5)])
    assert only(held, 1).demand_searches is None
    assert only(shown, 1).demand_searches == 50


def test_released_days_count(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, SEARCH, "zone_code", "1", sessions=5), row(D2, SEARCH, "zone_code", "1", sessions=5),
        row(D3, SEARCH, "zone_code", "1", sessions=3),
    ])
    assert only(dash, 1).released_days == 2


def test_demand_reads_search_completed_only(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, SEARCH, "zone_code", "1", events=7), row(D1, UNMET, "zone_code", "1", events=900),
    ])
    assert only(dash, 1).demand_searches == 7


def test_zone_names_from_markers(monkeypatch):
    dash = dashboard(monkeypatch, [], zone(1, name_fr="Zone du port", name_ar="منطقة الميناء"), zone(2))
    assert (only(dash, 1).zone_name_fr, only(dash, 1).zone_name_ar) == ("Zone du port", "منطقة الميناء")
    assert (only(dash, 2).zone_name_fr, only(dash, 2).zone_name_ar) == (None, None)


def test_name_falls_back_to_the_group_when_the_marker_has_none(monkeypatch):
    dash = dashboard(monkeypatch, [], zone(1, name_fr="Zone de la poste", marker=False))
    assert only(dash, 1).zone_name_fr == "Zone de la poste" and only(dash, 1).zone_name_ar is None


def test_visible_zone_without_lots_is_listed_with_zero_supply(monkeypatch):
    group, marker = zone(5, lots=0)
    monkeypatch.setattr(dashboard_dalila.tools, "group_lots", lambda **kw: SimpleNamespace(groups=[]))
    monkeypatch.setattr(dashboard_dalila.tools, "zone_markers", lambda: SimpleNamespace(zones=[marker]))
    assert [(z.zone_code, z.lots) for z in dashboard_dalila.load_supply()] == [(5, 0)]


def test_demand_for_a_zone_with_no_supply_row_is_kept(monkeypatch):
    dash = dashboard(monkeypatch, [row(D1, SEARCH, "zone_code", "99", events=8, sessions=6)], zone(1))
    ghost = only(dash, 99)
    assert (ghost.supply_lots, ghost.supply_area_m2, ghost.demand_searches) == (0, 0, 8)


def test_non_numeric_zone_value_is_ignored(monkeypatch):
    dash = dashboard(monkeypatch, [row(D1, SEARCH, "zone_code", "abc", events=8, sessions=6)], zone(1))
    assert [r.zone_code for r in dash.demand_supply.rows] == [1] and only(dash, 1).demand_searches is None
