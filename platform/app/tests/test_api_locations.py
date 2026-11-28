"""Tender location over HTTP (#51), synthetic lots in the memory store."""
import pytest

from app.api import app
from modules.identity.testing import signed_in_client
from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.tests.helpers import lot

WORKS = "أشغال تهيئة المنطقة الصناعية النخيل 03 من ولاية الواحة"
OFFICE = "اقتناء أثاث المكاتب بعنوان 2026"


@pytest.fixture
def repo(monkeypatch):
    r = InMemoryRepository([lot(1, "under_evaluation", object=WORKS), lot(2, "opened", object=OFFICE)])
    monkeypatch.setattr(service, "repository", lambda: r)
    return r


def client_for(monkeypatch, roles):
    return signed_in_client(app, monkeypatch, roles)


def test_tenders_carry_location_and_filter(monkeypatch, repo):
    client, _ = client_for(monkeypatch, ["procurement_officer"])
    body = client.get("/tenders").json()
    assert [(t["n"], t["zone"], t["governorate"], t["directorate"], t["location_status"]) for t in body] == [
        (1, "النخيل 03", "الواحة", None, "proposed"), (2, None, None, None, "none")]
    assert [t["n"] for t in client.get("/tenders", params={"location_status": "none"}).json()] == [2]
    assert [t["n"] for t in client.get("/tenders", params={"zone": "النخيل 03"}).json()] == [1]
    assert client.get("/tenders", params={"location_status": "bogus"}).status_code == 422


def test_officer_validates_and_history_names_the_session_user(monkeypatch, repo):
    client, user = client_for(monkeypatch, ["procurement_officer"])
    r = client.put("/tenders/1/location", json={"zone": "النخيل 03", "directorate": "الإدارة الفنية",
                                                 "confirmed": True, "note": "vu sur le plan"})
    assert r.status_code == 200 and r.json()["validated_by"] == user.id
    assert r.json()["proposed_zone"] == "النخيل 03"
    assert client.get("/tenders", params={"directorate": "الإدارة الفنية"}).json()[0]["location_status"] == "validated"
    history = client.get("/tenders/1/location/history").json()
    assert [(h["directorate"], h["validated_by"]) for h in history] == [("الإدارة الفنية", user.id)]


def test_rejections(monkeypatch, repo):
    client, _ = client_for(monkeypatch, ["procurement_officer"])
    assert client.put("/tenders/1/location", json={"zone": "X"}).status_code == 422             # not confirmed
    assert client.put("/tenders/99/location", json={"zone": "X", "confirmed": True}).status_code == 422
    assert client.put("/tenders/1/location", json={"zone": "X", "confirmed": True,
                                                   "validated_by": "someone"}).status_code == 422  # actor from session
    assert repo.list_locations() == []


def test_only_the_procurement_officer_may_validate(monkeypatch, repo):
    for roles in (["director_general"], ["committee_secretariat"], ["finance"]):
        client, _ = client_for(monkeypatch, roles)
        assert client.put("/tenders/1/location", json={"zone": "X", "confirmed": True}).status_code == 403
        assert client.get("/tenders/1/location/history").status_code == 200
    assert repo.list_locations() == []
