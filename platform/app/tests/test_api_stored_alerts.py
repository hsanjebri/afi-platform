"""Stored alerts over HTTP and the CLI (#47), synthetic lots in the memory store."""
import pytest

from app.api import app
from modules.identity.testing import signed_in_client
from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.tests.helpers import AS_OF, lot


@pytest.fixture
def repo(monkeypatch):
    r = InMemoryRepository([
        lot(1, "under_evaluation", opening=3 - 121, sent_for_evaluation=-100),          # reminder
        lot(2, "approved_waiting_signature", opening=-30 - 121, board_date=-60),         # escalation
    ])
    monkeypatch.setattr(service, "repository", lambda: r)
    service.sync_alerts(AS_OF, r)
    return r


@pytest.fixture
def client(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    return client


def test_list_filter_and_keep_the_computed_route(client, repo):
    body = client.get("/alerts/stored").json()
    assert [(a["n"], a["level"], a["status"]) for a in body] == [(2, "escalation", "new"), (1, "reminder", "new")]
    assert [a["n"] for a in client.get("/alerts/stored", params={"level": "reminder"}).json()] == [1]
    assert client.get("/alerts/stored", params={"n": 2}).json()[0]["audience"] == ["director_general"]
    assert client.get("/alerts/stored", params={"status": "bogus"}).status_code == 422
    assert len(client.get("/alerts", params={"as_of": AS_OF.isoformat()}).json()) == 2   # unchanged route


def test_acknowledge_and_history(client, repo):
    a = client.get("/alerts/stored", params={"n": 1}).json()[0]
    r = client.post(f"/alerts/{a['id']}/acknowledge", json={"by": "Responsable achats", "note": "relancé"})
    assert r.status_code == 200 and r.json()["status"] == "acknowledged"
    history = client.get(f"/alerts/{a['id']}/history").json()
    assert [(h["action"], h["by"]) for h in history] == [("raised", None), ("acknowledged", "Responsable achats")]
    again = client.post(f"/alerts/{a['id']}/acknowledge", json={"by": "X"})
    assert again.status_code == 409 and "déjà" in again.json()["detail"]


def test_acknowledge_errors(client, repo):
    a = client.get("/alerts/stored").json()[0]
    assert client.post(f"/alerts/{a['id']}/acknowledge", json={"by": "  "}).status_code == 422
    assert client.post(f"/alerts/{a['id']}/acknowledge", json={}).status_code == 422
    assert client.post("/alerts/999/acknowledge", json={"by": "X"}).status_code == 404
    assert client.get("/alerts/999/history").status_code == 404


def test_cli_stored_and_ack(repo, capsys):
    from app.cli import main
    assert main(["alerts", "--stored"]) == 0
    out = capsys.readouterr().out
    assert "[ESCALADE  ] nouvelle" in out and "2 alerte(s) enregistrée(s)" in out
    alert_id = service.list_stored_alerts(n=1, repo=repo)[0].id
    assert main(["ack", str(alert_id), "--by", "Responsable achats", "--note", "vu"]) == 0
    assert "Rien n'a été envoyé" in capsys.readouterr().out
    assert main(["ack", str(alert_id), "--by", "X"]) == 2
    assert "déjà prise en compte" in capsys.readouterr().err
    assert main(["alerts", "--stored", "--status", "acknowledged"]) == 0
    assert "prise en compte" in capsys.readouterr().out
    assert main(["ack", "999", "--by", "X"]) == 2
