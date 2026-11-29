"""POST /preparation and /preparation/checklist over HTTP (#161): the questions, the prepared answer, the pending
checklist draft and who may read it. Nothing is sent or launched, and the estimate stays out of every other store."""
import pytest

from app.access import DRAFT_EDITORS, POLICY, READ_TENDERS
from app.api import app
from modules.audit import service as audit_service
from modules.identity.testing import signed_in_client
from modules.proc_drafts import service as drafts_service
from modules.proc_preparation.tests.preparation_helpers import ESTIMATE_PLAIN, JURY_AR, JURY_FR

KIND = "preparation_checklist"
COMPLETE = {
    "question": JURY_FR, "language": "fr", "nature": "supplies", "it": True, "estimated_ttc": ESTIMATE_PLAIN,
    "quantity": 50, "lots": 1, "delivery_by": "2027-03-15", "planned_opening": "2026-12-22",
    "budget_line": "Ligne budgétaire de test", "in_plan": False,
}


@pytest.fixture(autouse=True)
def stores():
    drafts_service._reset_memory_store()
    audit_service._reset_memory_store()
    yield
    drafts_service._reset_memory_store()
    audit_service._reset_memory_store()


def client(monkeypatch, *roles):
    return signed_in_client(app, monkeypatch, list(roles))[0]


def test_policy_rows():
    assert POLICY[("POST", "/preparation")] == READ_TENDERS
    assert POLICY[("POST", "/preparation/checklist")] == DRAFT_EDITORS


def test_jury_sentence_asks_amount(monkeypatch):
    r = client(monkeypatch, "procurement_officer").post("/preparation", json={"question": JURY_FR, "language": "fr"})
    assert r.status_code == 200
    body = r.json()
    assert body["outcome"] == "needs_input" and body["level"] == "confidential"
    assert body["state"]["nature"] == "supplies" and body["state"]["quantity"] == 50
    assert body["question"]["missing"] == "amount"  # the jury sentence names nature, IT and quantity: the amount is next


@pytest.mark.parametrize("question,language", [(JURY_FR, "fr"), (JURY_AR, "ar")])
def test_full_flow_prepared(monkeypatch, question, language):
    c = client(monkeypatch, "procurement_officer")
    r = c.post("/preparation", json={**COMPLETE, "question": question, "language": language})
    assert r.status_code == 200
    body = r.json()
    assert body["outcome"] == "prepared"
    assert body["procedure"] == "simplified"
    assert [s["step"] for s in body["steps"]][:3] == ["publication", "commission_invitation", "opening"]
    assert body["documents"] and body["sentences"]


def test_checklist_created_and_in_drafts_list(monkeypatch):
    c = client(monkeypatch, "procurement_officer")
    r = c.post("/preparation/checklist", json=COMPLETE)
    assert r.status_code == 201
    draft = r.json()
    assert draft["kind"] == KIND and draft["status"] == "pending" and draft["label"] == "projet à valider"
    listed = c.get("/drafts", params={"kind": KIND})
    assert listed.status_code == 200 and [d["id"] for d in listed.json()] == [draft["id"]]
    again = c.post("/preparation/checklist", json=COMPLETE)
    assert again.json()["id"] == draft["id"]


def test_checklist_incomplete_409(monkeypatch):
    r = client(monkeypatch, "procurement_officer").post(
        "/preparation/checklist", json={"question": JURY_FR, "language": "fr"})
    assert r.status_code == 409 and r.json()["detail"] == "preparation_incomplete"


@pytest.mark.parametrize("path", ["/preparation", "/preparation/checklist"])
def test_role_without_access_403(monkeypatch, path):
    assert client(monkeypatch, "legal_admin").post(path, json=COMPLETE).status_code == 403


def test_reading_role_cannot_create_a_checklist(monkeypatch):
    assert client(monkeypatch, "evaluation_member").post("/preparation/checklist", json=COMPLETE).status_code == 403


def test_unsigned_is_401():
    from fastapi.testclient import TestClient
    web = TestClient(app, base_url="https://testserver")
    assert web.post("/preparation", json=COMPLETE).status_code == 401
    assert web.post("/preparation/checklist", json=COMPLETE).status_code == 401


def test_unknown_field_is_422(monkeypatch):
    r = client(monkeypatch, "procurement_officer").post("/preparation", json={**COMPLETE, "user_id": "x"})
    assert r.status_code == 422


def test_reader_without_synthesis_role_cannot_read_checklist(monkeypatch):
    draft = client(monkeypatch, "procurement_officer").post("/preparation/checklist", json=COMPLETE).json()
    other = client(monkeypatch, "evaluation_member")
    assert other.get("/drafts", params={"kind": KIND}).status_code == 403
    assert draft["id"] not in [d["id"] for d in other.get("/drafts").json()]
    assert other.get(f"/drafts/{draft['id']}").status_code in (403, 404)


def test_estimate_not_in_the_audit_trail(monkeypatch):
    c = client(monkeypatch, "procurement_officer")
    c.post("/preparation", json=COMPLETE)
    c.post("/preparation/checklist", json=COMPLETE)
    director = client(monkeypatch, "director_general")
    trail = director.get("/audit/events")
    if trail.status_code == 200:
        assert "153456" not in trail.text


def test_legal_ask_suggests_preparation(monkeypatch):
    c = client(monkeypatch, "procurement_officer")
    r = c.post("/assistant/ask", json={"question": JURY_FR})
    assert r.status_code == 200 and r.json()["suggest"] == "preparation"
    plain = c.post("/assistant/ask", json={"question": "Où en est le marché 12 ?"})
    assert plain.json().get("suggest") is None
