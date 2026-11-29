"""GET /dashboard/dalila/phase-two: roles, window rules and the payload equal to the contract output. No database."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.access import DALILA_INSIGHT_READERS, POLICY
from app.api import app
from modules.identity.testing import signed_in_client
from modules.insights import contract, service
from modules.insights.contract import BreakdownRow, InsightsUnavailable

ROUTE = "/dashboard/dalila/phase-two"
YESTERDAY = date(2026, 11, 27)
TURN = "dalila_conversation.turn_completed"
TOP_KEYS = {"day_from", "day_to", "min_sessions", "journey", "language", "channel", "incentives"}


def _row(dimension, value, events=10, sessions=5):
    return BreakdownRow(day=YESTERDAY, event_name=TURN, dimension=dimension, value=value, n_events=events,
                        n_sessions=sessions)


@pytest.fixture
def summary(monkeypatch):
    rows = [_row("step", "governorate", 30, 10), _row("step", "zone", 20, 8), _row("step", "area", 9, 4),
            _row("language", "fr", 40, 9), _row("language", "ar", 5, 4)]

    def read_summary(engine, day_from, day_to, event_name):
        return [r for r in rows if day_from <= r.day <= day_to and (event_name is None or r.event_name == event_name)]

    monkeypatch.setattr(service.sql_store, "read_summary", read_summary)
    monkeypatch.setattr(service, "get_engine", lambda: None)
    monkeypatch.setattr(service.sql_store, "tunis_date", lambda engine, now: YESTERDAY + timedelta(days=1))


def _client(monkeypatch, roles):
    client, _ = signed_in_client(app, monkeypatch, roles)
    return client


def test_policy_entry_is_the_dalila_insight_readers():
    assert POLICY[("GET", ROUTE)] == DALILA_INSIGHT_READERS == {"dalila_admin", "afi_agent"}


def test_anonymous_gets_401(summary):
    assert TestClient(app).get(ROUTE).status_code == 401


@pytest.mark.parametrize("role", ["procurement_officer", "committee_secretariat", "director_general",
                                  "evaluation_member", "technical", "finance", "legal_admin", "super_admin"])
def test_procurement_roles_get_403(monkeypatch, summary, role):
    assert _client(monkeypatch, [role]).get(ROUTE).status_code == 403


@pytest.mark.parametrize("role", ["dalila_admin", "afi_agent"])
def test_dalila_roles_get_200(monkeypatch, summary, role):
    r = _client(monkeypatch, [role]).get(ROUTE)
    assert r.status_code == 200, r.text
    assert set(r.json()) == TOP_KEYS


def test_payload_equals_contract_output(monkeypatch, summary):
    body = _client(monkeypatch, ["afi_agent"]).get(ROUTE).json()
    expected = contract.dalila_phase_two(date.fromisoformat(body["day_from"]), date.fromisoformat(body["day_to"]))
    assert body == expected.model_dump(mode="json")
    assert [(c["step"], c["n_sessions"], c["continuation"]) for c in body["journey"]] == [
        ("governorate", 10, None), ("zone", 8, 0.8)]                     # area (4 sessions) is held
    assert [(c["language"], c["n_sessions"]) for c in body["language"]] == [("fr", 9)]
    assert body["incentives"] == {"status": "not_collected", "cells": []}


def test_default_window_is_30_days_ending_yesterday(monkeypatch, summary):
    body = _client(monkeypatch, ["afi_agent"]).get(ROUTE).json()
    assert (body["day_from"], body["day_to"]) == ("2026-10-29", "2026-11-27")


def test_reversed_window_422(monkeypatch, summary):
    r = _client(monkeypatch, ["afi_agent"]).get(ROUTE, params={"day_from": "2026-11-27", "day_to": "2026-11-20"})
    assert r.status_code == 422


def test_bad_date_422(monkeypatch, summary):
    assert _client(monkeypatch, ["afi_agent"]).get(ROUTE, params={"day_from": "nope"}).status_code == 422


def test_unavailable_store_gives_503(monkeypatch, summary):
    def down(*args, **kwargs):
        raise InsightsUnavailable("down")

    monkeypatch.setattr(service.sql_store, "read_summary", down)
    r = _client(monkeypatch, ["afi_agent"]).get(ROUTE)
    assert r.status_code == 503 and r.json()["detail"] == {"reason": "summaries_unavailable"}
