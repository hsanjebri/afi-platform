"""Wiring of the sources reader: access table through the real app, health entry, daily schedule, suite store."""
import os

import pytest

import app.worker as worker
from app.api import MODULES, app
from modules.dalila_sources.adapters import http as sources_http
from modules.dalila_sources.contract import DocumentNotFound
from modules.identity.contract import ROLES
from modules.identity.testing import signed_in_client
from fastapi.testclient import TestClient

ROUTES = [
    ("GET", "/dalila/sources"), ("GET", "/dalila/sources/runs"), ("GET", "/dalila/sources/documents"),
    ("GET", "/dalila/sources/documents/d-1"), ("POST", "/dalila/sources/documents/d-1/decision"),
]


def _send(client, method, path):
    return client.post(path, json={"decision": "confirmed"}) if method == "POST" else client.get(path)


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_only_dalila_admin_reaches_the_source_routes(monkeypatch, method, path):
    assert _send(TestClient(app), method, path).status_code == 401
    for role in ROLES:
        client, _ = signed_in_client(app, monkeypatch, [role])
        status = _send(client, method, path).status_code
        assert (status not in (401, 403)) == (role == "dalila_admin"), role


def test_decision_takes_the_reviewer_from_the_session(monkeypatch):
    seen: list[tuple] = []

    def fake(document_id, decision, decided_by):
        seen.append((document_id, decision, decided_by))
        raise DocumentNotFound(document_id)

    monkeypatch.setattr(sources_http.contract, "decide_document", fake)
    client, user = signed_in_client(app, monkeypatch, ["dalila_admin"])
    r = client.post("/dalila/sources/documents/d-1/decision", json={"decision": "confirmed"})
    assert r.status_code == 404
    assert seen == [("d-1", "confirmed", user.id)]


def test_decision_body_cannot_name_the_reviewer(monkeypatch):
    seen: list[tuple] = []
    monkeypatch.setattr(sources_http.contract, "decide_document", lambda *args: seen.append(args))
    client, _ = signed_in_client(app, monkeypatch, ["dalila_admin"])
    r = client.post("/dalila/sources/documents/d-1/decision",
                    json={"decision": "confirmed", "decided_by": "someone-else"})
    assert r.status_code == 422 and seen == []


def test_health_route_lists_module():
    assert "dalila_sources" in MODULES
    body = TestClient(app).get("/health/dalila_sources").json()
    assert body["module"] == "dalila_sources" and body["status"] == "ok"


def test_beat_runs_reader_daily():
    entry = worker.celery.conf.beat_schedule["dalila-sources-daily"]
    assert entry["task"] == "dalila_sources.read_sources"
    assert entry["schedule"].hour == {5} and entry["schedule"].minute == {0}
    assert worker.celery.conf.timezone == "Africa/Tunis"
    assert sum(e["task"] == "dalila_sources.read_sources" for e in worker.celery.conf.beat_schedule.values()) == 1
    assert "dalila_sources.read_sources" in worker.celery.tasks


def test_task_calls_contract_with_schedule_trigger(monkeypatch):
    calls: list[tuple] = []

    class Report:
        def model_dump(self, mode):
            calls.append(("dump", mode))
            return {"status": "completed"}

    monkeypatch.setattr("modules.dalila_sources.contract.run_sources",
                        lambda *a, **k: calls.append(("run", a, k)) or Report())
    assert worker.read_sources() == {"status": "completed"}
    assert calls == [("run", ("schedule",), {}), ("dump", "json")]


def test_task_result_carries_no_text(monkeypatch):
    result = worker.read_sources()  # memory store, no configured file: a real run that reads nothing
    assert set(result) == {"id", "trigger", "status", "error", "started_at", "finished_at", "counts", "items"}
    assert result["trigger"] == "schedule" and result["items"] == []


def test_suite_uses_the_memory_store():
    assert os.environ["DALILA_SOURCES_STORE"] == "memory"
