"""The OR routes answer 200 for a tender with a lot that has no opening, J120 or step date."""
import pytest

from app.api import app
from modules.identity.testing import signed_in_client
from modules.proc_contracts import contract as contracts
from modules.proc_contracts.contract import TenderLot


@pytest.fixture
def client(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    dated = TenderLot(id="9990.1", n=9990, lot_index=1, status="under_evaluation",
                      opening="2026-10-28T00:00:00", sent_for_evaluation="2026-11-17T00:00:00",
                      j120="2027-02-26T00:00:00")
    undated = TenderLot(id="9990.2", n=9990, lot_index=2, status="published")
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: [dated, undated])
    monkeypatch.setattr(contracts, "list_plan", lambda *a, **k: [])
    return client


def test_tender_risk_route_with_an_undated_lot(client):
    r = client.get("/tenders/9990/risk", params={"n_runs": 100})
    assert r.status_code == 200
    lots = {x["lot_id"]: x for x in r.json()["lots"]}
    assert lots["9990.1"]["risk"] is not None
    assert lots["9990.2"]["risk"] is None
    assert lots["9990.2"]["flags"] == ["missing_j120", "missing_step_dates"]


def test_save_routes_list_the_undated_lot(client):
    for url in ("/tenders/9990/save", "/or/save"):
        r = client.get(url, params={"threshold": 0.99})
        assert r.status_code == 200
        statuses = {x["lot_id"]: x["status"] for x in r.json()}
        assert statuses["9990.2"] == "missing_dates"
