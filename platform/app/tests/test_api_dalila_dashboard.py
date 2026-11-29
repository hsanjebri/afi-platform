"""GET /dashboard/dalila: who may read it, its default window, and its error codes. No database: the summary is faked
below `breakdowns` so the 5-session threshold still runs."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import access
from app.access import DALILA_INSIGHT_READERS, POLICY, PUBLIC
from app.api import app
from modules.dalila_tools.contract import DataChanged, DataNotImported
from modules.identity.testing import signed_in_client
from modules.insights import dashboard_dalila, service
from modules.insights.contract import BreakdownRow, InsightsUnavailable

ROUTE = "/dashboard/dalila"
YESTERDAY = date(2026, 11, 27)
SEARCH = "dalila_conversation.search_completed"
UNMET = "dalila_conversation.search_unmet"
TURN = "dalila_conversation.turn_completed"
TOP_KEYS = {"day_from", "day_to", "min_sessions", "demand_supply", "unmet_demand", "sector_trends",
            "governorate_trends", "unanswered"}


def _row(day, event, dimension="all", value="", events=10, sessions=5):
    return BreakdownRow(day=day, event_name=event, dimension=dimension, value=value, n_events=events,
                        n_sessions=sessions)


@pytest.fixture
def summary(monkeypatch):
    rows = [
        _row(YESTERDAY, SEARCH, "zone_code", "1", events=12, sessions=6),
        _row(YESTERDAY, SEARCH, "zone_code", "2", events=40, sessions=4),            # held
        _row(YESTERDAY, UNMET, "all", events=3, sessions=5),
        _row(YESTERDAY, TURN, "all", events=20, sessions=8),
        _row(YESTERDAY, TURN, "outcome", "restate", events=5, sessions=5),
    ]
    calls: list[tuple] = []

    def read_summary(engine, day_from, day_to, event_name):
        calls.append((day_from, day_to))
        return [r for r in rows if day_from <= r.day <= day_to and (event_name is None or r.event_name == event_name)]

    monkeypatch.setattr(service.sql_store, "read_summary", read_summary)
    monkeypatch.setattr(service, "get_engine", lambda: None)
    monkeypatch.setattr(service.sql_store, "tunis_date", lambda engine, now: YESTERDAY + timedelta(days=1))
    group = SimpleNamespace(key=1, zone_name_fr="Zone du port", lot_count=4, area_sum=20000, area_missing=0)
    marker = SimpleNamespace(code=1, name_fr="Zone du port", name_ar="منطقة الميناء")
    monkeypatch.setattr(dashboard_dalila.tools, "group_lots", lambda **kw: SimpleNamespace(groups=[group]))
    monkeypatch.setattr(dashboard_dalila.tools, "zone_markers", lambda: SimpleNamespace(zones=[marker]))
    return calls


def _client(monkeypatch, roles):
    client, _ = signed_in_client(app, monkeypatch, roles)
    return client


def test_anonymous_gets_401(summary):
    assert TestClient(app).get(ROUTE).status_code == 401


@pytest.mark.parametrize("role", ["procurement_officer", "committee_secretariat", "director_general",
                                  "evaluation_member", "technical", "finance", "legal_admin", "super_admin"])
def test_other_roles_get_403(monkeypatch, summary, role):
    assert _client(monkeypatch, [role]).get(ROUTE).status_code == 403


def test_procurement_officer_gets_403(monkeypatch, summary):
    assert _client(monkeypatch, ["procurement_officer"]).get(ROUTE).status_code == 403


def test_dalila_admin_gets_payload(monkeypatch, summary):
    r = _client(monkeypatch, ["dalila_admin"]).get(ROUTE)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == TOP_KEYS and body["min_sessions"] == 5
    assert body["demand_supply"]["rows"][0]["demand_searches"] is None   # zone 2 (4 sessions) withholds the whole zone breakdown: zone 1 is not shown alone
    assert body["sector_trends"]["sector_captured"] is False
    assert body["unmet_demand"]["daily_total"][0]["n_events"] == 3
    day = body["unanswered"]["days"][0]
    assert (day["unanswered"], day["turns"], day["rate"]) == (5, 20, 0.25)


def test_afi_agent_gets_payload(monkeypatch, summary):
    assert _client(monkeypatch, ["afi_agent"]).get(ROUTE).status_code == 200


def test_default_window_is_30_days_ending_yesterday(monkeypatch, summary):
    body = _client(monkeypatch, ["afi_agent"]).get(ROUTE).json()
    assert body["day_to"] == "2026-11-27" and body["day_from"] == "2026-10-29"
    assert (date.fromisoformat(body["day_to"]) - date.fromisoformat(body["day_from"])).days + 1 == 30


def test_explicit_window_is_used_and_needs_no_clock(monkeypatch, summary):
    monkeypatch.setattr(service.sql_store, "tunis_date",
                        lambda *a: (_ for _ in ()).throw(AssertionError("clock read")))
    body = _client(monkeypatch, ["afi_agent"]).get(ROUTE, params={"start": "2026-11-20", "end": "2026-11-27"}).json()
    assert (body["day_from"], body["day_to"]) == ("2026-11-20", "2026-11-27")


def test_only_start_given_ends_yesterday(monkeypatch, summary):
    body = _client(monkeypatch, ["afi_agent"]).get(ROUTE, params={"start": "2026-11-20"}).json()
    assert (body["day_from"], body["day_to"]) == ("2026-11-20", "2026-11-27")


def test_only_end_given_starts_29_days_before(monkeypatch, summary):
    body = _client(monkeypatch, ["afi_agent"]).get(ROUTE, params={"end": "2026-11-27"}).json()
    assert body["day_from"] == "2026-10-29"


@pytest.mark.parametrize("params", [{"start": "2026-13-01"}, {"end": "yesterday"}, {"start": "20261120"}])
def test_bad_date_422(monkeypatch, summary, params):
    assert _client(monkeypatch, ["afi_agent"]).get(ROUTE, params=params).status_code == 422


def test_reversed_window_422(monkeypatch, summary):
    r = _client(monkeypatch, ["afi_agent"]).get(ROUTE, params={"start": "2026-11-27", "end": "2026-11-20"})
    assert r.status_code == 422


def test_window_over_366_days_422(monkeypatch, summary):
    client = _client(monkeypatch, ["afi_agent"])
    start = date(2025, 11, 27)
    end = start + timedelta(days=365)                                    # 366 days counted inclusively: the limit
    assert client.get(ROUTE, params={"start": start.isoformat(), "end": end.isoformat()}).status_code == 200
    over = start - timedelta(days=1)                                     # 367 days
    assert client.get(ROUTE, params={"start": over.isoformat(), "end": end.isoformat()}).status_code == 422


def test_unavailable_store_gives_503(monkeypatch, summary):
    def down(*args, **kwargs):
        raise InsightsUnavailable("down")

    monkeypatch.setattr(service.sql_store, "read_summary", down)
    r = _client(monkeypatch, ["afi_agent"]).get(ROUTE)
    assert r.status_code == 503 and r.json()["detail"] == {"reason": "summaries_unavailable"}


@pytest.mark.parametrize("error, reason", [(DataNotImported("none"), "data_not_imported"),
                                           (DataChanged("moved"), "data_changed")])
def test_missing_supply_data_gives_503_not_zeros(monkeypatch, summary, error, reason):
    def refused(**kwargs):
        raise error

    monkeypatch.setattr(dashboard_dalila.tools, "group_lots", refused)
    r = _client(monkeypatch, ["afi_agent"]).get(ROUTE)
    assert r.status_code == 503 and r.json()["detail"] == {"reason": reason}


def test_route_not_public():
    assert POLICY[("GET", ROUTE)] != PUBLIC
    assert POLICY[("GET", ROUTE)] == DALILA_INSIGHT_READERS == frozenset({"dalila_admin", "afi_agent"})
    # the visitor conversation is public; the dashboard of what visitors asked is not
    assert POLICY[("POST", "/dalila/conversation")] == PUBLIC


def test_payload_holds_no_visitor_text_or_identifier(monkeypatch, summary):
    flat = _client(monkeypatch, ["dalila_admin"]).get(ROUTE).text
    for word in ("device_id", "conversation_id", "session_ref", "requested_area", '"text"'):
        assert word not in flat


def test_access_module_exposes_the_reader_set():
    assert access.DALILA_INSIGHT_READERS == DALILA_INSIGHT_READERS
