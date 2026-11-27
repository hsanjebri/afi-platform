import pytest
from fastapi.testclient import TestClient

from app.api import MODULES, app


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def test_root_redirects_to_docs(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/docs"


def test_every_module_has_a_health_route(client):
    for name in MODULES:
        body = client.get(f"/health/{name}").json()
        assert body["module"] == name and body["status"] in ("ok", "degraded", "down", "stub")
    overall = client.get("/health").json()
    assert set(overall["modules"]) == set(MODULES)
    assert client.get("/health/unknown").status_code == 404


@pytest.mark.afi_data
def test_health_ok_with_data(client):
    assert client.get("/health").json()["status"] == "ok"
    body = client.get("/health/proc_contracts").json()
    assert body["details"] == {"source": "json", "tender_lots": 51} and body["db_schema"] == "proc_contracts"


@pytest.mark.afi_data
def test_tenders_list_and_filter(client):
    r = client.get("/tenders")
    assert r.status_code == 200 and len(r.json()) == 51
    r = client.get("/tenders", params={"status": "under_evaluation"})
    assert {t["id"] for t in r.json()} == {"11.1", "11.2", "11.3", "12"}
    assert client.get("/tenders", params={"status": "bogus"}).status_code == 422


@pytest.mark.afi_data
def test_tender_risk(client):
    r = client.get("/tenders/10/risk")
    assert r.status_code == 200
    body = r.json()
    assert body["n"] == 10 and abs(body["risk"] - 9 / 13) < 0.015
    assert body["run"]["label"] == "simulé" and body["run"]["seed"] == 42
    assert body["critical_paths"][0]["steps"][-1]["step"] == "signature_date"
    assert client.get("/tenders/999/risk").status_code == 404
    assert client.get("/tenders/10/risk", params={"n_runs": 5}).status_code == 422


@pytest.mark.afi_data
def test_schedule(client):
    r = client.post("/or/schedule", json={})
    assert r.status_code == 200
    body = r.json()
    assert body["solver_status"] == "OPTIMAL" and body["label"] == "simulé"
    r = client.post("/or/schedule", json={"lot_ids": ["14.2"], "settings": {
        "board_sessions": [{"date": "2026-12-10", "capacity": 1}]}})
    a = r.json()["assignments"]
    assert [(x["lot_id"], x["board_session"], x["expired"]) for x in a] == [("14.2", "2026-12-10", False)]


@pytest.mark.afi_data
def test_what_if(client):
    r = client.post("/or/what-if", json={"changes": {
        "evaluation_max_days": 30, "extra_board_sessions": [{"date": "2026-12-11", "capacity": 10}]}})
    assert r.status_code == 200
    body = r.json()
    assert "12" in body["saved_by_risk"]
    assert body["expected_expirations_new"] < body["expected_expirations_old"]
    bad = client.post("/or/what-if", json={"base": {"signature_delay_days": [9, 2]}})
    assert bad.status_code == 422


def test_penalty(client):
    r = client.get("/rules/penalty", params={"amount_excl_vat": 100000, "daily_rate": "1/600", "days_late": 31})
    assert r.status_code == 200
    body = r.json()
    assert body["value"] == "5000.000" and body["details"]["capped"] is True
    assert "human_validation_required" in body["flags"] and body["source"]
    r = client.get("/rules/penalty", params={"amount_excl_vat": 100000, "daily_rate": "1/600", "days_late": 30})
    assert r.json()["details"]["capped"] is False and r.json()["value"] == "5000.000"
    assert client.get("/rules/penalty", params={"amount_excl_vat": 1, "daily_rate": "1/0",
                                                "days_late": 1}).status_code == 422
    assert client.get("/rules/penalty", params={"amount_excl_vat": 1, "daily_rate": "abc",
                                                "days_late": 1}).status_code == 422
    assert client.get("/rules/penalty", params={"amount_excl_vat": 1, "daily_rate": "1/600",
                                                "days_late": -1}).status_code == 422


@pytest.mark.afi_data
def test_alerts_endpoints(client):
    body = client.get("/alerts", params={"as_of": "2026-11-27"}).json()
    assert len(body) == 13 and body[0]["level"] == "escalation"
    due = client.get("/alerts", params={"as_of": "2026-11-27", "level": ["due"]}).json()
    assert [(a["lot_id"], a["milestone"]) for a in due] == [("15.1", "j90")]
    (a,) = client.get("/tenders/10/alerts", params={"as_of": "2026-11-28"}).json()
    assert a["level"] == "reminder" and a["message"].startswith("AO 10 : J120 dans 5 jours")
    assert "legal_reference" in a and a["legal_reference"] is None   # catalogue citation still missing
    assert client.get("/alerts", params={"level": ["bogus"]}).status_code == 422


@pytest.mark.afi_data
def test_record_event_endpoint_guards(client):
    body = {"step": "evaluation_report", "on": "2026-11-27", "recorded_by": "Responsable achats"}
    r = client.post("/lots/12/events", json=body)                      # not confirmed
    assert r.status_code == 422 and "BF18" in r.json()["detail"]
    r = client.post("/lots/12/events", json=body | {"confirmed": True})  # JSON store: read-only
    assert r.status_code == 409 and "lecture seule" in r.json()["detail"]
    assert client.post("/lots/12/events", json=body | {"step": "nope"}).status_code == 422
    assert client.get("/lots/12/events").json() == []
