"""Builders for the Dalila dashboard tests: summary rows that go through the real threshold, and a fake lot supply.

The summary is replaced one level below `breakdowns` (the SQL read), so `projection.visible` really runs: a test that
builds the payload from a row with 4 sessions proves the row never reaches the screen.
"""
from datetime import date, timedelta
from types import SimpleNamespace

from modules.insights import contract as insights
from modules.insights import dashboard_dalila, service
from modules.insights.contract import BreakdownRow, DalilaDashboard

SEARCH = "dalila_conversation.search_completed"
UNMET = "dalila_conversation.search_unmet"
TURN = "dalila_conversation.turn_completed"
DAY_FROM = date(2026, 11, 1)
DAY_TO = date(2026, 11, 27)
D1 = date(2026, 11, 20)
D2 = date(2026, 11, 21)
D3 = date(2026, 11, 22)


def row(day: date, event: str, dimension: str = "all", value: str = "", events: int = 10, sessions: int = 5) -> BreakdownRow:
    return BreakdownRow(day=day, event_name=event, dimension=dimension, value=value, n_events=events,
                        n_sessions=sessions)


def use_summary(monkeypatch, rows: list[BreakdownRow]) -> None:
    """The SQL read returns these raw rows (the threshold is applied by `breakdowns` afterwards)."""
    def read_summary(engine, day_from, day_to, event_name):
        return [r for r in rows if day_from <= r.day <= day_to and (event_name is None or r.event_name == event_name)]

    monkeypatch.setattr(service.sql_store, "read_summary", read_summary)
    monkeypatch.setattr(service, "get_engine", lambda: None)


def zone(code: int, *, lots: int = 4, area: int = 20000, missing: int = 0, name_fr: str | None = None,
         name_ar: str | None = None, marker: bool = True):
    """(group, marker) as `dalila_tools` returns them; marker None when the zone has no map marker."""
    group = SimpleNamespace(key=code, zone_name_fr=name_fr, lot_count=lots, area_sum=area, area_missing=missing)
    mark = SimpleNamespace(code=code, name_fr=name_fr, name_ar=name_ar) if marker else None
    return group, mark


def use_supply(monkeypatch, *zones) -> None:
    groups = [g for g, _ in zones]
    markers = [m for _, m in zones if m is not None]
    monkeypatch.setattr(dashboard_dalila.tools, "group_lots", lambda **kw: SimpleNamespace(groups=groups))
    monkeypatch.setattr(dashboard_dalila.tools, "zone_markers", lambda: SimpleNamespace(zones=markers))


def dashboard(monkeypatch, rows: list[BreakdownRow], *zones, day_from: date = DAY_FROM,
              day_to: date = DAY_TO) -> DalilaDashboard:
    use_summary(monkeypatch, rows)
    use_supply(monkeypatch, *(zones or (zone(1),)))
    return insights.dalila_dashboard(day_from, day_to)


def all_cells(dash: DalilaDashboard):
    """Every released cell of the payload, whatever the view."""
    un = dash.unmet_demand
    return [*un.daily_total, *un.by_zone, *un.by_governorate, *un.by_area_band, *un.by_outcome,
            *dash.sector_trends.cells, *dash.governorate_trends.cells, *dash.unanswered.by_outcome]


def days(n: int, start: date = D1) -> list[date]:
    return [start + timedelta(days=i) for i in range(n)]
