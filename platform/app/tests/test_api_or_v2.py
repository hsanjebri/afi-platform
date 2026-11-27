import re

import pytest

from app.api import app
from modules.identity.testing import signed_in_client


@pytest.fixture
def client(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    return client


def test_validation_without_data(client):
    assert client.get("/or/backtest").status_code == 422                       # as_of required
    r = client.get("/or/backtest", params={"as_of": "2026-12-31", "truth_date": "2026-11-27"})
    assert r.status_code == 422 and "truth_date" in r.json()["detail"]
    for bad in ("0", "-1", "1.5", "abc"):
        assert client.get("/tenders/10/save", params={"threshold": bad}).status_code == 422
        assert client.get("/or/save", params={"threshold": bad}).status_code == 422


def test_backtest_endpoint(client):
    # Day 0 = 2026-11-27; 2026-10-01 is day -57. Tenders 101 to 118 (the default n, 1 to 5, matches no
    # synthetic tender). Open on 10-01: 104.1, 104.2, 104.3, 105, 106, 107, 108, 109, 110, 111.1, 111.2,
    # 114, 117, 118 = 14 rows; 101, 102, 103 not launched, 112, 115, 116 signed, 113 unsuccessful go to
    # not_open. Row 1 is lot 104.1 (opening -60, J120 +61, not expired), so its risk is simulated.
    params = {"as_of": "2026-10-01", "truth_date": "2026-11-27", "n": list(range(101, 119))}
    body = client.get("/or/backtest", params=params).json()
    assert body["label"] == "simulé" and len(body["rows"]) == 14
    assert body["rows"][0]["lot_id"] == "104.1"
    assert body["rows"][0]["risk_display"].endswith("(simulé)") and body["brier_score"] is not None
    only_105 = client.get("/or/backtest", params={"as_of": "2026-10-01", "n": [105]}).json()
    assert [r["lot_id"] for r in only_105["rows"]] == ["105"]


def test_save_endpoints(client):
    (res,) = client.get("/tenders/106/save").json()
    # 106: board done at -3 (counts as day 0), J120 = -116 + 121 = +5, only the signature remains: delay
    # uniform on the 13 whole days 3..15; it passes J120 for 6..15, so risk is 10/13 = 76.9 %, shown as
    # 77 % give or take the Monte Carlo noise (+-1.5 points).
    assert res["status"] == "saved" and res["label"] == "simulé"
    shown = re.fullmatch(r"(\d+) % \(simulé\)", res["current_display"])
    assert shown and abs(int(shown[1]) - 100 * 10 / 13) <= 1.5
    assert all(o["risk_display"].endswith("(simulé)") for o in res["options"])
    assert res["options"][0]["actions"][0]["description"].startswith("Signer le contrat")
    assert client.get("/tenders/999/save").status_code == 404
    # 110: J120 = -127 + 121 = -6, already past and unsigned: expired, a fact, not a simulation.
    expired = client.get("/tenders/110/save").json()[0]
    assert expired["status"] == "expired" and expired["current_display"] == "100 % (constaté)"
    # Open lots with a risk >= 0.5: 105, 106, 107, 108, 109, 110, 111.1, 111.2, 118 (nine).
    everything = client.get("/or/save", params={"threshold": 0.5}).json()
    assert len(everything) == 9


def test_risk_display_on_existing_endpoints(client):
    # 118: report -60, J120 = -95 + 121 = +26. The earliest commission is +7, the next board is the one
    # anchored on the last board (-2) + 28 = +26, and signing needs at least 3 more days: after J120 on
    # every path, so the simulated risk is 1.0, shown as "> 99 % (simulé)".
    body = client.get("/tenders/118/risk").json()
    assert body["risk_display"] == "> 99 % (simulé)" and body["lots"][0]["label"] == "simulé"
    # 108: J120 = -124 + 121 = -3, passed and unsigned: observed.
    assert client.get("/tenders/108/risk").json()["lots"][0]["risk_display"] == "100 % (constaté)"
    wi = client.post("/or/what-if", json={}).json()
    assert all("old_display" in d and "new_display" in d for d in wi["lots"])
