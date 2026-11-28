"""The trust gate over HTTP (#50): a reminder from a real stored alert, edited, validated, downloaded; roles and
the session decide who may do what, never the body."""
from datetime import UTC, datetime, timedelta

import pytest

from app.api import app
from modules.audit import service as audit_service
from modules.identity import contract as identity
from modules.identity.testing import add_account, signed_in_client, use_memory_identity
from modules.proc_contracts import contract as contracts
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


OPENING_ROUTES = ["/drafts/opening-checklists", "/drafts/opening-minutes"]


def hold_tender(monkeypatch, opening, n=41):
    held = [contracts.TenderLot(id=f"{n}.1", n=n, lot_index=1, lot="Lot fictif", reference="REF-FICTIVE-1",
                                object="Objet fictif", nature="ordinary", opening=opening, status="published")]
    monkeypatch.setattr(contracts, "get_tender", lambda t: [x for x in held if x.n == t])


@pytest.mark.parametrize("path", OPENING_ROUTES)
def test_opening_drafts_role_matrix(monkeypatch, path):
    hold_tender(monkeypatch, datetime(2020, 1, 6, 10, 30, tzinfo=UTC))
    from fastapi.testclient import TestClient
    assert TestClient(app).post(path, json={"tender_n": 41}).status_code == 401
    for role in ("finance", "technical", "legal_admin"):
        client, _ = as_role(monkeypatch, role)
        assert client.post(path, json={"tender_n": 41}).status_code == 403, role
    for i, role in enumerate(("procurement_officer", "committee_secretariat", "director_general")):
        client, user = as_role(monkeypatch, role)
        r = client.post(path, json={"tender_n": 41})
        assert r.status_code == 201, role
        d = r.json()
        assert (d["status"], d["label"], d["target"]) == ("pending", "projet à valider", "tender:41")
        if i == 0:  # later callers get the same pending draft, made by the first
            assert d["created_by"] == user.id


@pytest.mark.parametrize("path", OPENING_ROUTES)
def test_opening_draft_unknown_tender_is_404(monkeypatch, path):
    hold_tender(monkeypatch, None)
    officer, _ = as_role(monkeypatch, "procurement_officer")
    assert officer.post(path, json={"tender_n": 999}).status_code == 404


def test_opening_minutes_future_is_409(monkeypatch):
    hold_tender(monkeypatch, datetime.now(UTC) + timedelta(days=30))
    officer, _ = as_role(monkeypatch, "procurement_officer")
    r = officer.post("/drafts/opening-minutes", json={"tender_n": 41})
    assert r.status_code == 409 and "pas encore eu lieu" in r.json()["detail"]
    assert officer.post("/drafts/opening-checklists", json={"tender_n": 41}).status_code == 201  # no date condition


@pytest.mark.parametrize("path", OPENING_ROUTES)
def test_opening_draft_document_downloads(monkeypatch, path):
    hold_tender(monkeypatch, datetime(2020, 1, 6, 10, 30, tzinfo=UTC))
    officer, _ = as_role(monkeypatch, "procurement_officer")
    d = officer.post(path, json={"tender_n": 41}).json()
    doc = officer.get(f"/drafts/{d['id']}/document")
    assert doc.status_code == 200 and doc.headers["content-type"] == DOCX
    assert documents.BANNER_PENDING in documents.docx_text(doc.content)


SYNTHESIS = "/drafts/dg-syntheses"


def test_dg_synthesis_role_matrix(monkeypatch):
    from fastapi.testclient import TestClient
    assert TestClient(app).post(SYNTHESIS, json={}).status_code == 401
    for role in ("finance", "technical", "evaluation_member", "legal_admin"):
        client, _ = as_role(monkeypatch, role)
        assert client.post(SYNTHESIS, json={}).status_code == 403, role
    for role in ("procurement_officer", "committee_secretariat", "director_general"):
        drafts_service._reset_memory_store()   # the first caller of the day is the creator
        client, user = as_role(monkeypatch, role)
        r = client.post(SYNTHESIS, json={})
        assert r.status_code == 201, role
        d = r.json()
        assert (d["kind"], d["label"], d["status"], d["created_by"]) == (
            "dg_synthesis", "projet à valider", "pending", user.id), role


def test_dg_synthesis_rejects_extra_body_field(monkeypatch):
    officer, _ = as_role(monkeypatch, "procurement_officer")
    assert officer.post(SYNTHESIS, json={"as_of": "2026-01-01"}).status_code == 422


def test_dg_synthesis_data_unavailable_is_409(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("down")
    monkeypatch.setattr(contracts, "list_tenders", boom)
    officer, _ = as_role(monkeypatch, "procurement_officer")
    r = officer.post(SYNTHESIS, json={})
    assert r.status_code == 409 and "indisponibles" in r.json()["detail"]
    assert officer.get("/drafts", params={"kind": "dg_synthesis"}).json() == []


def test_dg_synthesis_document_downloads(monkeypatch):
    officer, _ = as_role(monkeypatch, "procurement_officer")
    d = officer.post(SYNTHESIS, json={}).json()
    doc = officer.get(f"/drafts/{d['id']}/document")
    assert doc.status_code == 200 and doc.headers["content-type"] == DOCX
    assert doc.headers["content-disposition"].startswith("attachment; filename=")
    assert documents.BANNER_PENDING in documents.docx_text(doc.content)


def sessions(monkeypatch, *roles):
    """Several clients whose sessions live together (as_role replaces the identity store on every call)."""
    from fastapi.testclient import TestClient
    from modules.identity.contract import SESSION_COOKIE
    repo = use_memory_identity(monkeypatch)
    out = []
    for role in roles:
        user, password = add_account(repo, [role])
        client = TestClient(app, base_url="https://testserver")
        client.cookies.set(SESSION_COOKIE, identity.login(user.email, password).token)
        out.append(client)
    return out


def test_dg_synthesis_read_refused_outside_risk_readers(monkeypatch):
    director, finance = sessions(monkeypatch, "director_general", "finance")
    synthesis = director.post(SYNTHESIS, json={}).json()
    reminder = director.post("/drafts/reminders", json={"alert_id": alert_id(director, 1)}).json()
    assert synthesis["id"] != reminder["id"]
    refusal = "Votre profil ne permet pas de lire ce projet."
    one = finance.get(f"/drafts/{synthesis['id']}")
    assert one.status_code == 403 and one.json()["detail"] == refusal
    assert "critical" not in one.text
    doc = finance.get(f"/drafts/{synthesis['id']}/document")
    assert doc.status_code == 403 and doc.content and DOCX not in doc.headers.get("content-type", "")
    assert finance.get("/drafts", params={"kind": "dg_synthesis"}).status_code == 403
    listed = finance.get("/drafts")
    assert listed.status_code == 200
    assert [x["id"] for x in listed.json()] == [reminder["id"]]   # the synthesis is omitted, the reminder is not
    assert finance.get(f"/drafts/{reminder['id']}").status_code == 200
    assert finance.get(f"/drafts/{reminder['id']}/document").status_code == 200
    assert director.get(f"/drafts/{synthesis['id']}").status_code == 200
    assert director.get(f"/drafts/{synthesis['id']}/document").status_code == 200
    kinds = director.get("/drafts", params={"kind": "dg_synthesis"})
    assert kinds.status_code == 200 and [x["id"] for x in kinds.json()] == [synthesis["id"]]
    assert {x["id"] for x in director.get("/drafts").json()} == {synthesis["id"], reminder["id"]}


def test_synthesis_creators_may_read_risk():
    from app.access import DRAFT_EDITORS, DRAFT_VALIDATORS
    from modules.insights.contract import RISK_READERS
    from modules.proc_drafts.contract import SYNTHESIS_READER_ROLES
    assert DRAFT_EDITORS <= RISK_READERS and DRAFT_VALIDATORS <= RISK_READERS
    assert SYNTHESIS_READER_ROLES == RISK_READERS


def test_briefing_route_unchanged():
    from app.access import POLICY, READ_TENDERS
    assert POLICY[("POST", "/assistant/briefing")] == READ_TENDERS
