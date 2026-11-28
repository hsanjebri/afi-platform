"""Annual plan vs tracking table over HTTP (#52), synthetic data in the memory store."""
import pytest

from app.api import app
from modules.identity.testing import signed_in_client
from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import PlanItem
from modules.proc_contracts.tests.helpers import lot

WORKS = "أشغال تهيئة المنطقة الصناعية النخيل 03 من ولاية الواحة"
OFFICE = "اقتناء أثاث المكاتب بعنوان 2026"


@pytest.fixture
def repo(monkeypatch):
    r = InMemoryRepository(
        [lot(1, "opened", object=WORKS, kind="works", tuneps_insertion=-200),
         lot(2, "opened", object=OFFICE, kind="supplies_services")],
        [PlanItem(id="tender-1", n=1, kind="tender", object="أشغال تهيئة المنطقة الصناعية النخيل 3",
                  estimated_cost_kdt=9000, planned={"publish": "2026-03"}),
         PlanItem(id="consultation-1", n=1, kind="consultation", object="دراسة مرورية")])
    monkeypatch.setattr(service, "repository", lambda: r)
    return r


def test_report_and_decision(monkeypatch, repo):
    client, user = signed_in_client(app, monkeypatch, ["procurement_officer"])
    body = client.get("/plan/matching").json()
    assert [(t["n"], t["plan_n"], t["status"], t["reason"]) for t in body["tenders"]] == [
        (1, 1, "proposed", None), (2, None, "unmatched", "no_plan_line_of_this_kind")]
    assert body["consultations_excluded"] == 1 and body["to_decide"] == 2
    publish = next(s for s in body["tenders"][0]["steps"] if s["step"] == "publish")
    assert publish["planned"] == "2026-03" and publish["months_late"] == 2

    r = client.put("/tenders/2/plan-link", json={"plan_n": None, "confirmed": True, "note": "budget de fonctionnement"})
    assert r.status_code == 200 and r.json()["decided_by"] == user.id
    assert client.get("/plan/matching").json()["to_decide"] == 1
    assert [h["plan_n"] for h in client.get("/tenders/2/plan-link/history").json()] == [None]


def test_rejections(monkeypatch, repo):
    client, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    assert client.put("/tenders/1/plan-link", json={"plan_n": 1}).status_code == 422          # not confirmed
    assert client.put("/tenders/1/plan-link", json={"plan_n": 9, "confirmed": True}).status_code == 422
    assert client.put("/tenders/1/plan-link", json={"confirmed": True}).status_code == 422    # plan_n required
    assert client.put("/tenders/1/plan-link", json={"plan_n": 1, "confirmed": True,
                                                    "decided_by": "x"}).status_code == 422
    assert repo.list_plan_links() == []


def test_only_the_procurement_officer_decides(monkeypatch, repo):
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    assert client.get("/plan/matching").status_code == 200
    assert client.put("/tenders/1/plan-link", json={"plan_n": 1, "confirmed": True}).status_code == 403
