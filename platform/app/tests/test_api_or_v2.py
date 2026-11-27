import pytest
from fastapi.testclient import TestClient

from app.api import app


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def test_validation_without_data(client):
    assert client.get("/or/backtest").status_code == 422                       # as_of required
    r = client.get("/or/backtest", params={"as_of": "2026-12-31", "truth_date": "2026-11-27"})
    assert r.status_code == 422 and "truth_date" in r.json()["detail"]
    for bad in ("0", "-1", "1.5", "abc"):
        assert client.get("/tenders/10/save", params={"threshold": bad}).status_code == 422
        assert client.get("/or/save", params={"threshold": bad}).status_code == 422


@pytest.mark.afi_data
def test_backtest_endpoint(client):
    body = client.get("/or/backtest", params={"as_of": "2026-07-15", "truth_date": "2026-11-27"}).json()
    assert body["label"] == "simulé" and len(body["rows"]) == 14
    assert body["rows"][0]["risk_display"].endswith("(simulé)") and body["brier_score"] is not None
    only_3 = client.get("/or/backtest", params={"as_of": "2026-07-15", "n": [3]}).json()
    assert [r["lot_id"] for r in only_3["rows"]] == ["3"]


@pytest.mark.afi_data
def test_save_endpoints(client):
    (res,) = client.get("/tenders/10/save").json()
    assert res["status"] == "saved" and res["label"] == "simulé"
    assert res["current_display"] == "69 % (simulé)"
    assert all(o["risk_display"].endswith("(simulé)") for o in res["options"])
    assert res["options"][0]["actions"][0]["description"].startswith("Signer le contrat")
    assert client.get("/tenders/999/save").status_code == 404
    expired = client.get("/tenders/1/save").json()[0]
    assert expired["status"] == "expired" and expired["current_display"] == "100 % (constaté)"
    everything = client.get("/or/save", params={"threshold": 0.5}).json()
    assert len(everything) == 17


@pytest.mark.afi_data
def test_risk_display_on_existing_endpoints(client):
    body = client.get("/tenders/12/risk").json()
    assert body["risk_display"] == "> 99 % (simulé)" and body["lots"][0]["label"] == "simulé"
    assert client.get("/tenders/1/risk").json()["lots"][0]["risk_display"] == "100 % (constaté)"
    wi = client.post("/or/what-if", json={}).json()
    assert all("old_display" in d and "new_display" in d for d in wi["lots"])
