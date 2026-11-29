"""The Rassed forecast route: access, disclosure of the simulation, filters."""
from datetime import UTC, datetime

import pytest

from app.api import app
from modules.identity.testing import signed_in_client
from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import TenderLocation
from modules.proc_contracts.tests.helpers import lot

ROUTE = "/dashboard/rassed/forecast"
RISK_KEYS = {"p10", "p50", "p90"}


def _client(monkeypatch, roles):
    client, _ = signed_in_client(app, monkeypatch, roles)
    return client


def _use(monkeypatch):
    repo = InMemoryRepository([
        lot(1, "opened", opening=-30, object="Travaux de voirie ولاية صفاقس"),
        lot(2, "under_evaluation", opening=-60, sent_for_evaluation=-40, object="Fourniture"),
        lot(3, "opened", opening=-20, object="Fourniture"),
    ], [])
    repo.add_location(TenderLocation(n=2, zone="المنطقة الصناعية الأولى", governorate="Tunis",
                                     validated_by="test", validated_at=datetime(2026, 11, 1, tzinfo=UTC)))
    monkeypatch.setattr(service, "repository", lambda: repo)


def _values(value, key) -> list:
    """Every value stored under a key name anywhere in a JSON value."""
    if isinstance(value, dict):
        return [v for k, x in value.items() for v in ([x] if k == key else []) + _values(x, key)]
    if isinstance(value, list):
        return [v for x in value for v in _values(x, key)]
    return []


def test_risk_reader_gets_zones(monkeypatch):
    _use(monkeypatch)
    r = _client(monkeypatch, ["procurement_officer"]).get(ROUTE)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["risk_access"] == "full" and body["zones"]
    assert body["n_runs"] and body["seed"] is not None and body["thin_threshold"] is not None
    assert sum(z["lots"] for z in body["zones"]) == 3


def test_non_risk_reader_gets_restricted_and_no_dates(monkeypatch):
    _use(monkeypatch)
    r = _client(monkeypatch, ["evaluation_member"]).get(ROUTE)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["risk_access"] == "restricted" and body["zones"] == []
    assert body["n_runs"] is None and body["seed"] is None and body["thin_threshold"] is None
    for key in RISK_KEYS:
        assert not [v for v in _values(body, key) if v is not None]


def test_bad_period_is_422(monkeypatch):
    _use(monkeypatch)
    r = _client(monkeypatch, ["procurement_officer"]).get(ROUTE, params={"start": "2026-13", "end": "x"})
    assert r.status_code == 422


def test_role_outside_read_tenders_is_403(monkeypatch):
    assert _client(monkeypatch, ["legal_admin"]).get(ROUTE).status_code == 403


@pytest.mark.parametrize("roles", [["procurement_officer"], ["director_general"], ["evaluation_member"]])
def test_reading_roles_are_served(monkeypatch, roles):
    _use(monkeypatch)
    assert _client(monkeypatch, roles).get(ROUTE).status_code == 200
