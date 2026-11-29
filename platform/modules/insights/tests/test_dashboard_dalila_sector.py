"""The sector view through the real dashboard: rows go through the real `read_summary` stub and the real projection."""
from types import SimpleNamespace

from modules.insights import dashboard_dalila
from modules.insights.tests.dalila_dashboard_helpers import D1, D2, SEARCH, TURN, UNMET, dashboard, row


def clean_day(day):
    """Every Dalila row at 5 sessions or more; sector cells 6, 5, 5 sessions adding up to the `all` events."""
    return [
        row(day, SEARCH, "all", "", 20, 12), row(day, SEARCH, "governorate_id", "10", 20, 12),
        row(day, SEARCH, "zone_code", "1", 12, 7), row(day, SEARCH, "zone_code", "2", 8, 5),
        row(day, SEARCH, "sector", "sector_a", 8, 6), row(day, SEARCH, "sector", "sector_b", 6, 5),
        row(day, SEARCH, "sector", "sector_c", 6, 5),
        row(day, UNMET, "all", "", 6, 5), row(day, UNMET, "zone_code", "1", 6, 5),
        row(day, TURN, "all", "", 40, 12), row(day, TURN, "step", "zone", 10, 10),
        row(day, TURN, "outcome", "question", 30, 12),
    ]


def sector_cells(dash):
    return [(c.day, c.value, c.n_events, c.n_sessions) for c in dash.sector_trends.cells]


def test_clean_day_shows_every_sector_cell(monkeypatch):
    dash = dashboard(monkeypatch, clean_day(D1))
    assert sector_cells(dash) == [(D1, "sector_a", 8, 6), (D1, "sector_b", 6, 5), (D1, "sector_c", 6, 5)]


def test_day_with_a_sector_cell_at_4_shows_no_sector_cell(monkeypatch):
    rows = [r.model_copy(update=dict(n_sessions=4)) if r.value == "sector_c" else r for r in clean_day(D1)]
    assert sector_cells(dashboard(monkeypatch, rows)) == []


def test_round2_red_team_example_shows_no_sector_cell_through_the_dashboard(monkeypatch):
    rows = []
    for event in (SEARCH, UNMET):
        rows += [row(D1, event, "all", "", 16, 8), row(D1, event, "governorate_id", "10", 16, 8),
                 row(D1, event, "zone_code", "A", 9, 5), row(D1, event, "zone_code", "B", 7, 4)]
    rows += [row(D1, SEARCH, "sector", "sector_a", 8, 8), row(D1, SEARCH, "sector", "sector_b", 8, 8)]
    rows += [row(D1, TURN, "all", "", 40, 12), row(D1, TURN, "step", "zone", 10, 10),
             row(D1, TURN, "outcome", "question", 30, 12)]
    dash = dashboard(monkeypatch, rows)
    assert dash.sector_trends.cells == []
    # the zone breakdown of the day is withheld whole (zone B holds 4 sessions: zone A cannot be subtracted from
    # the total); the governorate view has a single cell at 8 sessions and keeps it
    assert dash.unmet_demand.by_zone == []
    assert [(c.value, c.n_events) for c in dash.governorate_trends.cells] == [("10", 16)]
    # control: the same zone at 5 sessions releases both sector cells
    control = [r.model_copy(update=dict(n_sessions=5)) if r.dimension == "zone_code" and r.value == "B" else r for r in rows]
    assert sector_cells(dashboard(monkeypatch, control)) == [(D1, "sector_a", 8, 8), (D1, "sector_b", 8, 8)]


def test_round1_5_5_4_shows_nothing_through_the_dashboard(monkeypatch):
    rows = [r for r in clean_day(D1) if r.dimension != "sector"]
    rows = [r.model_copy(update=dict(n_events=14, n_sessions=14)) if (r.event_name, r.dimension) == (SEARCH, "all") else r
            for r in rows]
    rows += [row(D1, SEARCH, "sector", "sector_a", 5, 5), row(D1, SEARCH, "sector", "sector_b", 5, 5),
             row(D1, SEARCH, "sector", "sector_c", 4, 4)]
    assert sector_cells(dashboard(monkeypatch, rows)) == []


def test_sector_view_has_no_total_or_all_cell(monkeypatch):
    dash = dashboard(monkeypatch, clean_day(D1))
    assert all(c.value in {"sector_a", "sector_b", "sector_c"} for c in dash.sector_trends.cells)
    assert "total" not in " ".join(dash.sector_trends.model_dump())
    assert sum(c.n_events for c in dash.sector_trends.cells) == 20      # a sum, but the view carries no total field


def test_sector_n_sessions_never_summed_across_days(monkeypatch):
    dash = dashboard(monkeypatch, clean_day(D1) + clean_day(D2))
    assert sorted({c.n_sessions for c in dash.sector_trends.cells}) == [5, 6]
    assert len(dash.sector_trends.cells) == 6
    assert "n_sessions" not in type(dash.sector_trends).model_fields


def test_a_held_cell_on_another_day_does_not_withhold(monkeypatch):
    rows = clean_day(D1) + [r.model_copy(update=dict(n_sessions=4)) if r.dimension == "zone_code" and r.value == "2" else r
                            for r in clean_day(D2)]
    assert {c.day for c in dashboard(monkeypatch, rows).sector_trends.cells} == {D1}


def test_labels_follow_the_catalogue(monkeypatch):
    options = (SimpleNamespace(slug="sector_a", label_fr="Secteur A", label_ar="قطاع أ"),
               SimpleNamespace(slug="sector_b", label_fr="Secteur B", label_ar="قطاع ب"))
    monkeypatch.setattr(dashboard_dalila.tools, "incentive_sector_options", lambda: options)
    dash = dashboard(monkeypatch, [])
    assert [(x.code, x.label_fr, x.label_ar) for x in dash.sector_trends.labels] == [
        ("sector_a", "Secteur A", "قطاع أ"), ("sector_b", "Secteur B", "قطاع ب")]


def test_sector_captured_true_with_fixture_vocabulary(monkeypatch):
    monkeypatch.setattr(dashboard_dalila, "sector_step_active", lambda: True)
    assert dashboard(monkeypatch, []).sector_trends.sector_captured is True
