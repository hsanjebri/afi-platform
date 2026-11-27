import pytest

from app.api import MODULES, app
from modules.identity.testing import signed_in_client


@pytest.fixture
def client(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    return client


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


@pytest.mark.integration  # guards and inference report on their tables: the database must be migrated first
def test_health_ok_with_synthetic_data(client):
    assert client.get("/health").json()["status"] == "ok"
    body = client.get("/health/proc_contracts").json()
    assert body["details"] == {"source": "json", "tender_lots": 21} and body["db_schema"] == "proc_contracts"


def test_tenders_list_and_filter_on_synthetic_set(client):
    r = client.get("/tenders")
    assert r.status_code == 200 and len(r.json()) == 21
    r = client.get("/tenders", params={"status": "under_evaluation"})
    assert {t["id"] for t in r.json()} == {"104.1", "104.2", "108", "111.1"}
    assert client.get("/tenders", params={"status": "bogus"}).status_code == 422


def test_tender_risk(client):
    r = client.get("/tenders/106/risk")
    assert r.status_code == 200
    body = r.json()
    # lot 106: board done at -3, J120 at -116 + 121 = +5. The signature is max(cur, 0) + 3 + k with k uniform in
    # 0..12 (13 whole delays 3..15), so it lands on day 3..15; it is late when it is after day 5, i.e. for
    # k = 3..12: 10 values out of 13. Monte Carlo noise at 10 000 runs stays below 0.015.
    assert body["n"] == 106 and abs(body["risk"] - 10 / 13) < 0.015
    assert body["run"]["label"] == "simulé" and body["run"]["seed"] == 42
    assert body["critical_paths"][0]["steps"][-1]["step"] == "signature_date"
    assert client.get("/tenders/999/risk").status_code == 404
    assert client.get("/tenders/106/risk", params={"n_runs": 5}).status_code == 422


def test_schedule_on_synthetic_set(client):
    r = client.post("/or/schedule", json={})
    assert r.status_code == 200
    body = r.json()
    assert body["solver_status"] == "OPTIMAL" and body["label"] == "simulé"
    r = client.post("/or/schedule", json={"lot_ids": ["114"], "settings": {
        "board_sessions": [{"date": "2026-12-10", "capacity": 1}]}})
    a = r.json()["assignments"]
    # lot 114 already went to the commission (-21), so it only needs the board; the single session on 2026-12-10
    # (+13) is the only choice. expired = session + median signature delay (3 + 6 = 9 days) after J120:
    # J120 = -70 + 121 = +51, and 13 + 9 = 22 <= 51, so the offer does not expire.
    assert [(x["lot_id"], x["board_session"], x["expired"]) for x in a] == [("114", "2026-12-10", False)]


def test_what_if_saves_lot_118(client):
    r = client.post("/or/what-if", json={"changes": {
        "extra_board_sessions": [{"date": "2026-12-11", "capacity": 10}]}})
    assert r.status_code == 200
    body = r.json()
    # lot 118: report at -60, J120 at -95 + 121 = +26. Base: earliest commission +7, board at least 7 days later
    # (+14); the board calendar is anchored on the last board date (-2) every 28 days, so the first board is at
    # +26 and the signature at least 3 days after: always late, risk 1.0. With a board on 2026-12-11 (+14) the
    # signature falls on day 17..29 and is late only for 27..29: 3 values out of 13, below the 0.5 threshold.
    assert "118" in body["saved_by_risk"]
    lot = next(x for x in body["lots"] if x["lot_id"] == "118")
    assert lot["old_risk"] >= 0.95 and abs(lot["new_risk"] - 3 / 13) < 0.015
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


def test_alerts_endpoints_on_synthetic_set(client):
    body = client.get("/alerts", params={"as_of": "2026-11-27"}).json()
    assert len(body) == 12 and body[0]["level"] == "escalation"
    due = client.get("/alerts", params={"as_of": "2026-11-27", "level": ["due"]}).json()
    assert [(a["lot_id"], a["milestone"]) for a in due] == [("105", "j90"), ("107", "j120")]
    (a,) = client.get("/tenders/106/alerts", params={"as_of": "2026-11-28"}).json()
    assert a["level"] == "reminder" and a["message"].startswith("AO 106 : J120 dans 4 jours")
    assert "legal_reference" in a and a["legal_reference"] is None   # catalogue citation still missing
    assert client.get("/alerts", params={"level": ["bogus"]}).status_code == 422


def test_record_event_endpoint_guards_on_synthetic_set(client):
    body = {"step": "evaluation_report", "on": "2026-11-27", "recorded_by": "Responsable achats"}
    r = client.post("/lots/108/events", json=body)                      # not confirmed
    assert r.status_code == 422 and "BF18" in r.json()["detail"]
    r = client.post("/lots/108/events", json=body | {"confirmed": True})  # JSON store: read-only
    assert r.status_code == 409 and "lecture seule" in r.json()["detail"]
    assert client.post("/lots/108/events", json=body | {"step": "nope"}).status_code == 422
    assert client.get("/lots/108/events").json() == []
