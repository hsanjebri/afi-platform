"""The actor of the two write routes is the signed-in user, never the request body."""
import pytest

from app.api import app
from modules.audit import contract as audit
from modules.identity.testing import signed_in_client
from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.tests.helpers import AS_OF, lot

STEP = {"step": "commission_file_complete", "on": "2026-11-10", "confirmed": True}


@pytest.fixture
def repo(monkeypatch):
    r = InMemoryRepository([
        lot(5, "at_commission", tuneps_insertion=-120, opening=-90, sent_for_evaluation=-80,
            evaluation_report=-40, commission_submission=-30),
        lot(1, "under_evaluation", opening=3 - 121, sent_for_evaluation=-100),
    ])
    monkeypatch.setattr(service, "repository", lambda: r)
    service.sync_alerts(AS_OF, r)
    return r


def audit_entries():
    return audit.list_events(module="proc_contracts", limit=1000)


def test_step_actor_is_the_session_user(monkeypatch, repo):
    client, user = signed_in_client(app, monkeypatch, ["committee_secretariat"])
    r = client.post("/lots/5/events", json=STEP)
    assert r.status_code == 201 and r.json()["recorded_by"] == user.id
    assert [e.recorded_by for e in repo.list_events("5")] == [user.id]


def test_acknowledge_actor_is_the_session_user(monkeypatch, repo):
    client, user = signed_in_client(app, monkeypatch, ["director_general"])
    alert_id = service.list_stored_alerts(n=1, repo=repo)[0].id
    r = client.post(f"/alerts/{alert_id}/acknowledge", json={})
    assert r.status_code == 200
    assert [(h.action, h.by) for h in repo.alert_history(alert_id)][-1] == ("acknowledged", user.id)


@pytest.mark.parametrize("route", ["step", "ack"])
@pytest.mark.parametrize("extra", [{"recorded_by": "Intrus"}, {"by": "Intrus"}, {"surprise": 1}])
def test_body_actor_is_refused(monkeypatch, repo, route, extra):
    client, _ = signed_in_client(app, monkeypatch, ["procurement_officer", "committee_secretariat"])
    alert_id = service.list_stored_alerts(n=1, repo=repo)[0].id
    events, history, entries = repo.list_events(), repo.alert_history(alert_id), audit_entries()
    url, body = ("/lots/5/events", STEP | extra) if route == "step" else (f"/alerts/{alert_id}/acknowledge", extra)
    assert client.post(url, json=body).status_code == 422
    assert repo.list_events() == events
    assert repo.alert_history(alert_id) == history
    assert audit_entries() == entries


def test_audit_actor_is_the_session_user(monkeypatch, repo):
    client, user = signed_in_client(app, monkeypatch, ["procurement_officer", "committee_secretariat"])
    alert_id = service.list_stored_alerts(n=1, repo=repo)[0].id
    assert client.post("/lots/5/events", json=STEP).status_code == 201
    assert client.post(f"/alerts/{alert_id}/acknowledge", json={}).status_code == 200
    (step,) = audit.list_events("lot:5")
    assert step.actor == user.id and step.actor_kind == "user" and step.validation.by == user.id
    (ack,) = [e for e in audit.list_events(f"alert:{alert_id}") if e.action == "proc_contracts.alert_acknowledged"]
    assert ack.actor == user.id and ack.actor_kind == "user"
    for entry in (step, ack):
        dumped = entry.model_dump_json()
        assert user.email not in dumped and user.display_name not in dumped
