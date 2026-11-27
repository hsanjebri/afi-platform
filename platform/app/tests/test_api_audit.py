"""Read-only audit routes: list, one entry, bounds, language, no write method."""
from datetime import UTC, datetime

import pytest

from app.api import app
from modules.identity.testing import signed_in_client
from modules.audit.contract import AuditEvent, record

NOW = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)


def seed(key, **over):
    data = dict(dedupe_key=key, at=NOW, actor="system", actor_kind="system", module="proc_contracts",
                action="proc_contracts.alert_raised", target="tender:1")
    data.update(over)
    return record(AuditEvent(**data))


@pytest.fixture
def client(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    return client


def test_list_returns_entries_with_one_line_each(client):
    seed("a")
    seed("b", target="tender:2")
    body = client.get("/audit/events").json()
    assert [e["target"] for e in body] == ["tender:2", "tender:1"]
    for e in body:
        assert e["line"].startswith("2026-11-27 09:00 UTC · system:system · proc_contracts.alert_raised")
        assert "\n" not in e["line"] and e["line"].endswith("sans validation humaine")


def test_list_filters_by_target_and_module(client):
    seed("a")
    seed("b", target="tender:2", module="proc_or", action="proc_or.schedule_proposed")
    assert [e["target"] for e in client.get("/audit/events", params={"target": "tender:2"}).json()] == ["tender:2"]
    assert [e["module"] for e in client.get("/audit/events", params={"module": "proc_contracts"}).json()] == [
        "proc_contracts"]
    assert client.get("/audit/events", params={"module": "nobody"}).json() == []


def test_limit_bounds(client):
    seed("a")
    assert client.get("/audit/events", params={"limit": 0}).status_code == 422
    assert client.get("/audit/events", params={"limit": 1001}).status_code == 422
    assert client.get("/audit/events", params={"limit": 1}).status_code == 200
    assert client.get("/audit/events", params={"limit": 1000}).status_code == 200


def test_get_one_and_404(client):
    stored = seed("a")
    r = client.get(f"/audit/events/{stored.id}")
    assert r.status_code == 200 and r.json()["id"] == stored.id and "line" in r.json()
    assert client.get("/audit/events/999").status_code == 404
    assert client.get("/audit/events/abc").status_code == 404


def test_lang_ar_returns_arabic_labels(client):
    seed("a")
    line = client.get("/audit/events", params={"lang": "ar"}).json()[0]["line"]
    assert "المصادر : لا شيء" in line and "دون مصادقة بشرية" in line
    assert client.get("/audit/events", params={"lang": "en"}).status_code == 422


def test_audit_routes_are_read_only(client):
    stored = seed("a")
    for path in ("/audit/events", f"/audit/events/{stored.id}"):
        for method in ("post", "put", "patch", "delete"):
            assert getattr(client, method)(path).status_code == 405, (method, path)


def test_health_audit_is_ok(client):
    r = client.get("/health/audit")
    assert r.status_code == 200 and r.json()["status"] == "ok"
