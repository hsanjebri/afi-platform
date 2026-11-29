"""The 5-session rule on the Dalila dashboard: a cell is shown at 5 sessions and hidden at 4, whatever the view."""
from datetime import date, timedelta

import pytest

from modules.insights import contract as insights
from modules.insights import service
from modules.insights.contract import MIN_SESSIONS, DalilaCell
from modules.insights.tests.dalila_dashboard_helpers import (
    D1, D2, DAY_FROM, DAY_TO, SEARCH, TURN, UNMET, all_cells, dashboard, row, use_summary, use_supply, zone,
)


def test_4_sessions_withholds_the_whole_group_5_shown(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, UNMET, "zone_code", "1", sessions=4),
        row(D1, UNMET, "zone_code", "2", sessions=5),
    ])
    assert dash.unmet_demand.by_zone == []                      # the 5 is not released next to a hidden 4
    shown = dashboard(monkeypatch, [row(D1, UNMET, "zone_code", "1", sessions=5),
                                    row(D1, UNMET, "zone_code", "2", sessions=5)])
    assert [(c.day, c.value, c.n_sessions) for c in shown.unmet_demand.by_zone] == [(D1, "1", 5), (D1, "2", 5)]


def test_zero_sessions_hidden_even_with_500_events(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, UNMET, "zone_code", "1", events=500, sessions=0),
        row(D1, UNMET, "all", "", events=500, sessions=0),
        row(D1, TURN, "all", "", events=500, sessions=0),
        row(D1, SEARCH, "governorate_id", "10", events=500, sessions=0),
    ])
    assert all_cells(dash) == [] and dash.unanswered.days == []
    assert dash.demand_supply.rows[0].demand_searches is None


def test_every_view_applies_the_threshold(monkeypatch):
    held = 4
    dash = dashboard(monkeypatch, [
        row(D1, UNMET, "all", sessions=held), row(D1, UNMET, "zone_code", "1", sessions=held),
        row(D1, UNMET, "governorate_id", "10", sessions=held), row(D1, UNMET, "area_band", "unknown", sessions=held),
        row(D1, UNMET, "outcome", "none_found", sessions=held),
        row(D1, SEARCH, "governorate_id", "10", sessions=held), row(D1, SEARCH, "zone_code", "1", sessions=held),
        row(D1, TURN, "all", sessions=held), row(D1, TURN, "outcome", "restate", sessions=held),
        # D2: a complete, clean partition (an `all` row, every other row at 5 or more); only the sector cell is held
        row(D2, SEARCH, "all", events=8, sessions=5), row(D2, SEARCH, "sector", "sector_a", events=8, sessions=held),
    ])
    assert dash.sector_trends.cells == []
    assert all(c.day != D1 for c in all_cells(dash))
    assert dash.demand_supply.rows[0].demand_searches is None and dash.unanswered.days == []


def test_total_released_while_subgroup_of_4_hidden(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, UNMET, "all", events=20, sessions=6),
        row(D1, UNMET, "zone_code", "1", events=12, sessions=4),
        row(D1, UNMET, "zone_code", "2", events=8, sessions=5),
    ])
    assert [c.n_events for c in dash.unmet_demand.daily_total] == [20]
    assert dash.unmet_demand.by_zone == []      # zone 1 (4 sessions) hides the group; zone 2 is not shown alone


def test_no_cell_has_zero_events(monkeypatch):
    dash = dashboard(monkeypatch, [
        row(D1, UNMET, "zone_code", "1", events=1, sessions=5),
        row(D1, UNMET, "zone_code", "2", events=0, sessions=5),     # cannot come from the database; never shown
    ])
    assert all(c.n_events >= 1 for c in all_cells(dash))
    assert [c.value for c in dash.unmet_demand.by_zone] == ["1"]
    with pytest.raises(ValueError):
        DalilaCell(day=D1, value="1", n_events=0, n_sessions=MIN_SESSIONS)
    with pytest.raises(ValueError):
        DalilaCell(day=D1, value="1", n_events=3, n_sessions=MIN_SESSIONS - 1)


def test_n_sessions_never_summed_across_days(monkeypatch):
    """Two days of 3 sessions are 6 visits at most, but each day is judged alone: nothing is released."""
    dash = dashboard(monkeypatch, [
        row(D1, SEARCH, "zone_code", "1", events=9, sessions=3),
        row(D2, SEARCH, "zone_code", "1", events=9, sessions=3),
    ])
    assert dash.demand_supply.rows[0].demand_searches is None
    assert dash.demand_supply.rows[0].released_days == 0
    # and a released day keeps its own session count: there is no field that adds sessions across days
    released = dashboard(monkeypatch, [row(D1, UNMET, "all", events=9, sessions=5),
                                       row(D2, UNMET, "all", events=9, sessions=5)])
    assert [c.n_sessions for c in released.unmet_demand.daily_total] == [5, 5]
    assert "n_sessions" not in type(released.demand_supply.rows[0]).model_fields


def test_min_sessions_reported_is_5(monkeypatch):
    dash = dashboard(monkeypatch, [])
    assert dash.min_sessions == 5 == MIN_SESSIONS


def test_the_dashboard_reads_only_through_breakdowns(monkeypatch):
    """The raw summary is never read by the dashboard: it calls `service.breakdowns` once per event it shows."""
    seen = []
    sector_calls = []
    returned = []
    real = service.breakdowns
    real_sector = service.sector_breakdowns

    def spy(day_from, day_to, event_name=None, engine=None):
        seen.append(event_name)
        out = real(day_from, day_to, event_name, engine)
        returned.extend(out)
        return out

    def spy_sector(*args, **kwargs):
        sector_calls.append(args)
        return real_sector(*args, **kwargs)

    use_summary(monkeypatch, [
        row(D1, SEARCH, "all", events=8, sessions=5), row(D1, SEARCH, "zone_code", "1", events=8, sessions=5),
        row(D1, SEARCH, "sector", "sector_a", events=500, sessions=500),
    ])
    use_supply(monkeypatch, zone(1))
    monkeypatch.setattr(service, "breakdowns", spy)
    monkeypatch.setattr(service, "sector_breakdowns", spy_sector)
    insights.dalila_dashboard(DAY_FROM, DAY_TO)
    assert sorted(seen) == sorted([SEARCH, UNMET, TURN])
    assert len(sector_calls) == 1
    assert returned and any(r.dimension != "sector" for r in returned)      # not vacuous: rows did come back
    assert all(r.dimension != "sector" for r in returned)


def test_window_366_ok_367_rejected(monkeypatch):
    use_summary(monkeypatch, [])
    use_supply(monkeypatch, zone(1))
    start = date(2026, 1, 1)
    assert insights.dalila_dashboard(start, start + timedelta(days=365)).day_to == start + timedelta(days=365)
    with pytest.raises(ValueError):
        insights.dalila_dashboard(start, start + timedelta(days=366))


def test_reversed_window_rejected(monkeypatch):
    use_summary(monkeypatch, [])
    with pytest.raises(ValueError):
        insights.dalila_dashboard(DAY_TO, DAY_FROM)
    one_day = dashboard(monkeypatch, [], day_from=DAY_TO, day_to=DAY_TO)
    assert one_day.day_from == one_day.day_to == DAY_TO
