"""The three read-only OR proposals over HTTP (#63): plan under capacity, assignment, payment schedule."""
import pytest
from fastapi.testclient import TestClient

from app.api import app
from modules.identity.testing import signed_in_client
from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import PlanItem

PLAN = [PlanItem(id=f"tender-{n}", n=n, kind="tender", object=f"o{n}", estimated_cost_kdt=1000.0,
                 planned={"publish": "2026-12"}) for n in (1, 2, 3)]


@pytest.fixture
def client(monkeypatch):
    r = InMemoryRepository([], PLAN)
    monkeypatch.setattr(service, "repository", lambda: r)
    c, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    return c


def test_plan_schedule_route(client):
    body = {"as_of": "2026-11-29", "capacity": [{"month": "2026-12", "seats": 2}, {"month": "2027-01", "seats": 2}]}
    r = client.post("/or/plan-schedule", json=body)
    assert r.status_code == 200
    res = r.json()
    assert res["label"] == "simulé" and res["requires_human_decision"] is True
    assert all(m["used"] <= m["capacity"] for m in res["month_load"])
    assert [m["used"] for m in res["month_load"]] == [2, 1] and res["delayed_count"] == 1
    assert client.post("/or/plan-schedule", json={**body, "capacity": []}).status_code == 422
    bad = {**body, "capacity": [{"month": "2026-12", "seats": -1}]}
    assert client.post("/or/plan-schedule", json=bad).status_code == 422
    assert client.post("/or/plan-schedule", json={"capacity": body["capacity"]}).status_code == 422


def test_assignment_route(client):
    people = [{"id": "a", "capacity_days": 6}, {"id": "b", "capacity_days": 6}]
    items = [{"id": f"w{i}", "effort_days": 3} for i in range(4)]
    r = client.post("/or/assignments", json={"items": items, "people": people})
    assert r.status_code == 200
    res = r.json()
    assert [x["load_days"] for x in res["loads"]] == [6, 6] and res["makespan_days"] == 6
    assert res["label"] == "simulé" and res["requires_human_decision"] is True
    assert client.post("/or/assignments", json={"items": items, "people": []}).status_code == 422
    assert client.post("/or/assignments", json={"items": [{"id": "w", "effort_days": 0}], "people": people}
                       ).status_code == 422
    assert client.post("/or/assignments", json={"items": items, "people": [{"id": "a", "capacity_days": -1}]}
                       ).status_code == 422


def payment_body(as_of: str):
    return {"as_of": as_of, "statements": [{"statement_id": "s1", "amount_tnd": "1000.500",
                                            "submitted_on": "2026-11-02", "special_case": True}]}


def test_payment_route_cites_article_103(client):
    r = client.post("/or/payment-schedule", json=payment_body("2026-12-20"))
    assert r.status_code == 200
    p = r.json()["payments"][0]
    assert p["payment_due"] == "2027-01-01" and p["days_left"] == 12
    assert {s["status"] for s in p["steps"]} == {"to_confirm"} and {s["source"] for s in p["steps"]} == {"Art. 103"}
    assert "rule_to_confirm" in r.json()["flags"]


def test_payment_route_overdue_boundary(client):
    on = client.post("/or/payment-schedule", json=payment_body("2027-01-01")).json()["payments"][0]
    assert on["days_left"] == 0 and "overdue" not in on["flags"]
    late = client.post("/or/payment-schedule", json=payment_body("2027-01-02")).json()["payments"][0]
    assert late["days_left"] == -1 and "overdue" in late["flags"]


def test_payment_route_unknown_contract_404(client):
    r = client.post("/or/payment-schedule", json={"as_of": "2026-12-20", "contract_ref": "does-not-exist"})
    assert r.status_code == 404


def test_payment_route_needs_one_source(client):
    assert client.post("/or/payment-schedule", json={"as_of": "2026-12-20"}).status_code == 422


def test_routes_require_authentication():
    anon = TestClient(app, base_url="https://testserver")
    for path, body in (("/or/plan-schedule", {"as_of": "2026-11-29", "capacity": [{"month": "2026-12", "seats": 1}]}),
                       ("/or/assignments", {"items": [{"id": "w", "effort_days": 1}],
                                            "people": [{"id": "a", "capacity_days": 1}]}),
                       ("/or/payment-schedule", payment_body("2026-12-20"))):
        assert anon.post(path, json=body).status_code in (401, 403)
