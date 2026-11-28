"""The trust gate over HTTP (#50): a reminder from a real stored alert, edited, validated, downloaded; roles and
the session decide who may do what, never the body."""
import pytest

from app.api import app
from modules.audit import service as audit_service
from modules.identity.testing import signed_in_client
from modules.proc_contracts import service as contracts_service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.tests.helpers import AS_OF, lot
from modules.proc_drafts import documents
from modules.proc_drafts import service as drafts_service

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.fixture(autouse=True)
def stores(monkeypatch):
    drafts_service._reset_memory_store()
    audit_service._reset_memory_store()
    repo = InMemoryRepository([
        lot(1, "under_evaluation", opening=3 - 121, sent_for_evaluation=-100),          # reminder
        lot(2, "approved_waiting_signature", opening=-30 - 121, board_date=-60),         # escalation
    ])
    monkeypatch.setattr(contracts_service, "repository", lambda: repo)
    contracts_service.sync_alerts(AS_OF, repo)
    yield
    drafts_service._reset_memory_store()
    audit_service._reset_memory_store()


def as_role(monkeypatch, role):
    return signed_in_client(app, monkeypatch, [role])


def alert_id(client, n):
    return client.get("/alerts/stored", params={"n": n}).json()[0]["id"]


def test_full_path_from_alert_to_validated_document(monkeypatch):
    officer, user = as_role(monkeypatch, "procurement_officer")
    a = alert_id(officer, 2)
    created = officer.post("/drafts/reminders", json={"alert_id": a})
    assert created.status_code == 201
    d = created.json()
    assert (d["status"], d["label"], d["target"], d["created_by"]) == ("pending", "projet à valider",
                                                                       f"alert:{a}", user.id)
    assert officer.post("/drafts/reminders", json={"alert_id": a}).json()["id"] == d["id"]   # one pending

    doc = officer.get(f"/drafts/{d['id']}/document")
    assert doc.status_code == 200 and doc.headers["content-type"] == DOCX
    assert "projet" in doc.headers["content-disposition"]
    assert documents.BANNER_PENDING in documents.docx_text(doc.content)

    edited = officer.post(f"/drafts/{d['id']}/edit", json={"changes": {"recipient": "Direction technique"}})
    assert edited.status_code == 200 and edited.json()["version"] == 2

    validated = officer.post(f"/drafts/{d['id']}/validate", json={"note": "à envoyer demain"})
    assert validated.status_code == 200 and validated.json()["decided_by"] == user.display_name
    text = documents.docx_text(officer.get(f"/drafts/{d['id']}/document").content)
    assert documents.BANNER_PENDING not in text and "Direction technique" in text

    history = officer.get(f"/drafts/{d['id']}").json()["history"]
    assert [h["action"] for h in history] == ["created", "edited", "validated"]
    assert officer.post(f"/drafts/{d['id']}/discard", json={}).status_code == 409


def test_computed_fields_and_body_identity_are_refused(monkeypatch):
    officer, _ = as_role(monkeypatch, "procurement_officer")
    d = officer.post("/drafts/reminders", json={"alert_id": alert_id(officer, 1)}).json()
    r = officer.post(f"/drafts/{d['id']}/edit", json={"changes": {"days_left": "99"}})
    assert r.status_code == 409 and "calculés" in r.json()["detail"]
    assert officer.post(f"/drafts/{d['id']}/validate", json={"by": "quelqu'un"}).status_code == 422
    assert officer.post(f"/drafts/{d['id']}/edit", json={"changes": {}}).status_code == 422


def test_secretariat_words_but_cannot_validate(monkeypatch):
    secretariat, _ = as_role(monkeypatch, "committee_secretariat")
    d = secretariat.post("/drafts/reminders", json={"alert_id": alert_id(secretariat, 1)}).json()
    assert secretariat.post(f"/drafts/{d['id']}/edit", json={"changes": {"subject": "Relance"}}).status_code == 200
    assert secretariat.post(f"/drafts/{d['id']}/validate", json={}).status_code == 403
    assert secretariat.post(f"/drafts/{d['id']}/discard", json={}).status_code == 403


def test_reader_roles_see_the_queue_but_change_nothing(monkeypatch):
    officer, _ = as_role(monkeypatch, "procurement_officer")
    d = officer.post("/drafts/reminders", json={"alert_id": alert_id(officer, 1)}).json()
    finance, _ = as_role(monkeypatch, "finance")
    assert [x["id"] for x in finance.get("/drafts", params={"status": "pending"}).json()] == [d["id"]]
    assert finance.post(f"/drafts/{d['id']}/edit", json={"changes": {"subject": "x"}}).status_code == 403
    assert finance.post("/drafts/reminders", json={"alert_id": 1}).status_code == 403


def test_unknown_ids(monkeypatch):
    officer, _ = as_role(monkeypatch, "procurement_officer")
    assert officer.get("/drafts/999").status_code == 404
    assert officer.get("/drafts/999/document").status_code == 404
    assert officer.post("/drafts/999/validate", json={}).status_code == 404
    assert officer.post("/drafts/reminders", json={"alert_id": 999}).status_code == 404


def test_access_table_matches_the_module_roles():
    from app.access import DRAFT_EDITORS, DRAFT_VALIDATORS
    from modules.proc_drafts.contract import EDITOR_ROLES, VALIDATOR_ROLES
    assert DRAFT_EDITORS == EDITOR_ROLES and DRAFT_VALIDATORS == VALIDATOR_ROLES
