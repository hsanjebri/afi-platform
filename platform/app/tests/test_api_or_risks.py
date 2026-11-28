"""GET /or/risks (#74): every open lot's risk for the dashboard, cached in memory per as_of."""
import pytest

from app.api import app
from kernel.config import get_settings
from modules.identity.testing import signed_in_client
from modules.proc_or.adapters import http as or_http


@pytest.fixture
def client(monkeypatch):
    or_http.clear_risks_cache()
    client, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    yield client
    or_http.clear_risks_cache()


def test_open_risks_shape(client):
    body = client.get("/or/risks").json()
    assert body["as_of"] == "2026-11-27" and body["label"] == "simulé"
    lots = {r["lot_id"]: r for r in body["lots"]}
    assert lots and all(r["status"] not in ("signed", "unsuccessful", "not_launched") for r in lots.values())
    # 118: after J120 on every path (see test_api_or_v2), shown as proc_or does
    assert lots["118"]["risk_display"] == "> 99 % (simulé)" and lots["118"]["simulated"] is True
    assert lots["118"]["signature_p10"] <= lots["118"]["signature_p50"] <= lots["118"]["signature_p90"]
    assert lots["118"]["current_step"] and lots["118"]["days_left"] == 26
    # 108: J120 passed and unsigned: a fact, no simulated signature dates
    assert lots["108"]["risk_display"] == "100 % (constaté)" and lots["108"]["label"] == "constaté"
    assert lots["108"]["signature_p50"] is None
    assert body["run"]["n_runs"] == 10_000 and body["run"]["assumptions"]


def test_cached_per_as_of_and_per_state_of_the_lots(client, monkeypatch):
    calls = []
    real = or_http.open_lot_risks
    monkeypatch.setattr(or_http, "open_lot_risks", lambda: calls.append(1) or real())
    first = client.get("/or/risks").json()
    assert client.get("/or/risks").json() == first and len(calls) == 1        # same day: from memory

    monkeypatch.setenv("AS_OF", "2026-11-28")
    get_settings.cache_clear()
    try:
        other = client.get("/or/risks").json()
        assert other["as_of"] == "2026-11-28" and len(calls) == 2              # another day: computed again
    finally:
        monkeypatch.setenv("AS_OF", "2026-11-27")
        get_settings.cache_clear()

    monkeypatch.setattr(or_http, "_lots_fingerprint", lambda: "a step was recorded")
    client.get("/or/risks")
    assert len(calls) == 3                                                     # lots changed: computed again


def test_cache_is_bounded(client, monkeypatch):
    for k in range(or_http._RISKS_CACHE_MAX + 3):
        monkeypatch.setattr(or_http, "_lots_fingerprint", lambda k=k: f"state {k}")
        monkeypatch.setattr(or_http, "open_lot_risks", lambda: ([], _run()))
        client.get("/or/risks")
    assert len(or_http._RISKS_CACHE) == or_http._RISKS_CACHE_MAX


def _run():
    from modules.proc_or.contract import ORSettings, RunInfo
    return RunInfo(as_of=get_settings().today(), n_runs=100, seed=1, assumptions=[], data_anomalies=[],
                   observed_samples={}, settings=ORSettings())


def test_roles(monkeypatch):
    finance, _ = signed_in_client(app, monkeypatch, ["finance"])
    assert finance.get("/or/risks").status_code == 403
    from fastapi.testclient import TestClient
    assert TestClient(app, base_url="https://testserver").get("/or/risks").status_code == 401
