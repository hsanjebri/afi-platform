from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.dalila_widget import contract, service
from modules.dalila_widget.adapters import http
from modules.dalila_widget.limiter import MemoryLimiter
from modules.dalila_widget.models import ConversationAnswer
from modules.dalila_widget.store import MemoryKeyStore

NOW = datetime(2026, 1, 1, tzinfo=UTC)
ORIGIN = "https://one.example"
THIRD_PARTY = "http://localhost:8080"
BODY = {"question": "Quelles zones ?", "context": {"language": "fr"}}


class SpyPort:
    def __init__(self):
        self.requests = []

    def answer(self, request):
        self.requests.append(request)
        return ConversationAnswer(text="ok", language=request.context.language, provisional=True, answerer="spy")


class Boom:
    def answer(self, request):
        raise RuntimeError("secret detail Quelles zones ?")


@pytest.fixture
def env(monkeypatch):
    store, limiter, port = MemoryKeyStore(), MemoryLimiter(lambda: 1_800_000_001.0), SpyPort()
    monkeypatch.setattr(service, "store", lambda: store)
    monkeypatch.setattr(service, "limiter", lambda: limiter)
    monkeypatch.setattr(service.audit, "record", lambda event: event)
    monkeypatch.setattr(http, "get_settings", lambda: SimpleNamespace(max_body_bytes=300))
    contract.use_conversation_port(port)
    app = FastAPI()
    app.include_router(http.router)
    yield TestClient(app), port
    contract.use_conversation_port(None)


def issue(origin=ORIGIN, limit=30):
    return contract.issue_site_key(site="One", allowed_origins=[origin], issued_by="admin",
                                   rate_limit_per_minute=limit, now=NOW)


def post(client, key=None, origin=ORIGIN, json=BODY, path="/dalila/widget/ask", **kw):
    headers = {}
    if key:
        headers["x-dalila-key"] = key
    if origin:
        headers["origin"] = origin
    return client.post(path, json=json, headers=headers, **kw)


def test_allowed_origin_answers_with_cors(env):
    client, port = env
    issued = issue()
    r = post(client, issued.key)
    assert r.status_code == 200 and r.json()["text"] == "ok" and r.json()["provisional"] is True
    assert r.headers["access-control-allow-origin"] == ORIGIN
    assert r.headers["vary"] == "Origin"
    assert r.headers["access-control-expose-headers"] == "Retry-After"
    assert "access-control-allow-credentials" not in r.headers
    assert port.requests[0].channel == "widget"


@pytest.mark.parametrize("key", [None, "dlw_" + "0" * 12 + "_nope", "garbage"])
def test_missing_or_unknown_key_401(env, key):
    client, _ = env
    issue()
    r = post(client, key)
    assert r.status_code == 401
    assert r.json()["error"] in {"missing_key", "unknown_key"}
    assert "access-control-allow-origin" not in r.headers


def test_revoked_key_401(env):
    client, _ = env
    issued = issue()
    contract.revoke_site_key(key_id=issued.record.key_id, revoked_by="admin", now=NOW)
    r = post(client, issued.key)
    assert r.status_code == 401 and r.json() == {"error": "revoked_key"}


def test_no_cors_header_on_wrong_origin(env):
    client, _ = env
    issued = issue()
    r = post(client, issued.key, origin="https://other.example")
    assert r.status_code == 403 and r.json() == {"error": "origin_not_allowed"}
    assert "access-control-allow-origin" not in r.headers
    r = post(client, issued.key, origin=None)
    assert r.status_code == 403


def test_rate_limit_429_with_retry_after(env):
    client, _ = env
    issued = issue(limit=2)
    for _ in range(2):
        assert post(client, issued.key).status_code == 200
    r = post(client, issued.key)
    assert r.status_code == 429 and r.json() == {"error": "rate_limited"}
    assert int(r.headers["retry-after"]) >= 1
    assert r.headers["access-control-allow-origin"] == ORIGIN


def test_body_limit_boundary(env):
    client, _ = env
    issued = issue()
    exact = '{"question":"' + "a" * (300 - len('{"question":""}')) + '"}'
    assert len(exact) == 300
    ok = client.post("/dalila/widget/ask", content=exact,
                     headers={"origin": ORIGIN, "x-dalila-key": issued.key, "content-type": "application/json"})
    assert ok.status_code == 200
    big = '{"question":"' + "a" * (301 - len('{"question":""}')) + '"}'
    r = client.post("/dalila/widget/ask", content=big,
                    headers={"origin": ORIGIN, "x-dalila-key": issued.key, "content-type": "application/json"})
    assert r.status_code == 413 and r.json() == {"error": "body_too_large"}
    assert r.headers["access-control-allow-origin"] == ORIGIN


@pytest.mark.parametrize("body", [{"question": ""}, {"nope": 1}, {"question": "a", "extra": 1},
                                  {"question": "a", "context": {"zone_code": 0}}])
def test_invalid_body_422_with_cors(env, body):
    client, port = env
    issued = issue()
    r = post(client, issued.key, json=body)
    assert r.status_code == 422 and r.json() == {"error": "invalid_request"}
    assert r.headers["access-control-allow-origin"] == ORIGIN
    assert port.requests == []


def test_malformed_json_422(env):
    client, _ = env
    issued = issue()
    r = client.post("/dalila/widget/ask", content="{bad",
                    headers={"origin": ORIGIN, "x-dalila-key": issued.key})
    assert r.status_code == 422


def test_port_failure_503_without_detail(env):
    client, _ = env
    issued = issue()
    contract.use_conversation_port(Boom())
    r = post(client, issued.key)
    assert r.status_code == 503 and r.json() == {"error": "answer_unavailable"}
    assert "secret" not in r.text and "Quelles" not in r.text and issued.key not in r.text


class BrokenLimiter:
    def hit(self, bucket, limit):
        raise RuntimeError("redis://user:pw@host " + bucket)


@pytest.mark.parametrize("path, body", [
    ("/dalila/widget/ask", {"error": "limiter_unavailable"}),
    ("/carte/chatbot", {"success": False, "answer": "", "error": "limiter_unavailable"}),
])
def test_limiter_failure_503_fails_closed(env, monkeypatch, path, body):
    client, port = env
    issued = issue()
    monkeypatch.setattr(service, "limiter", lambda: BrokenLimiter())
    r = post(client, issued.key, path=path, json={"question": "Quelles zones ?"})
    assert r.status_code == 503 and r.json() == body
    # the origin was checked against the key before the limiter ran, so the browser may read the refusal
    assert r.headers["access-control-allow-origin"] == ORIGIN
    assert r.headers["vary"] == "Origin"
    assert issued.key not in r.text and issued.record.key_id not in r.text
    assert "redis" not in r.text and "Quelles" not in r.text
    assert port.requests == []


def test_store_failure_503(env, monkeypatch):
    client, _ = env

    def down():
        raise RuntimeError("postgresql://user:pw@host")

    monkeypatch.setattr(service, "store", down)
    r = post(client, "dlw_" + "a" * 12 + "_x")
    assert r.status_code == 503 and r.json() == {"error": "store_unavailable"}
    assert "postgresql" not in r.text


def test_preflight_allowed_origin(env):
    client, _ = env
    issue()
    for path in ("/dalila/widget/ask", "/carte/chatbot"):
        r = client.options(path, headers={"origin": "HTTPS://One.example:443"})
        assert r.status_code == 204
        assert r.headers["access-control-allow-origin"] == ORIGIN
        assert r.headers["access-control-allow-methods"] == "POST"
        assert r.headers["access-control-allow-headers"] == "content-type, x-dalila-key, x-voice-consent, x-device-id"
        assert r.headers["access-control-max-age"] == "600"
        assert r.headers["vary"] == "Origin"


def test_preflight_unknown_origin_403(env):
    client, _ = env
    issue()
    for origin in ("https://other.example", "null", None):
        r = client.options("/dalila/widget/ask", headers={"origin": origin} if origin else {})
        assert r.status_code == 403
        assert "access-control-allow-origin" not in r.headers


def test_preflight_never_spends_quota(env):
    client, _ = env
    issued = issue(limit=1)
    for _ in range(3):
        client.options("/dalila/widget/ask", headers={"origin": ORIGIN})
    assert post(client, issued.key).status_code == 200


def test_never_wildcard(env):
    client, _ = env
    issued = issue()
    responses = [post(client, issued.key), post(client, issued.key, origin="https://other.example"),
                 client.options("/dalila/widget/ask", headers={"origin": ORIGIN}),
                 post(client, None, origin=None)]
    for r in responses:
        assert r.headers.get("access-control-allow-origin") != "*"
        assert r.headers["vary"] == "Origin"


def test_refusal_never_calls_port(env):
    client, port = env
    issued = issue(limit=1)
    post(client, None)
    post(client, "dlw_" + "0" * 12 + "_nope")
    post(client, issued.key, origin="https://other.example")
    assert post(client, issued.key).status_code == 200
    assert post(client, issued.key).status_code == 429
    revoked = issue(origin="https://two.example")
    contract.revoke_site_key(key_id=revoked.record.key_id, revoked_by="admin", now=NOW)
    post(client, revoked.key, origin="https://two.example")
    assert len(port.requests) == 1


def test_third_party_origin_end_to_end(env):
    client, _ = env
    issued = issue(origin=THIRD_PARTY)
    assert client.options("/dalila/widget/ask", headers={"origin": THIRD_PARTY}).status_code == 204
    r = post(client, issued.key, origin=THIRD_PARTY)
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == THIRD_PARTY


def test_legacy_old_body_with_extra_fields(env, monkeypatch):
    client, port = env
    monkeypatch.setattr(service, "_default_port", lambda: port)
    issued = issue()
    r = post(client, issued.key, path="/carte/chatbot",
             json={"question": "Quelles zones ?", "lang": "xx", "session_id": "s-1", "user": "x", "history": []})
    assert r.status_code == 200
    data = r.json()
    assert data["success"] is True and data["session_id"] == "s-1" and data["lang"] == "fr"
    assert data["answer"].startswith("[Réponse provisoire] ")
    assert port.requests[0].channel == "legacy"
    assert r.headers["access-control-allow-origin"] == ORIGIN


def test_legacy_with_key_and_no_origin(env):
    client, _ = env
    issued = issue()
    r = post(client, issued.key, origin=None, path="/carte/chatbot", json={"question": "Bonjour"})
    assert r.status_code == 200 and r.json()["session_id"] is None
    assert "access-control-allow-origin" not in r.headers


def test_legacy_refusal_shape(env):
    client, _ = env
    issued = issue()
    r = post(client, None, path="/carte/chatbot", json={"question": "a"})
    assert r.status_code == 401 and r.json() == {"success": False, "answer": "", "error": "missing_key"}
    r = post(client, issued.key, path="/carte/chatbot", json={"question": ""})
    assert r.status_code == 422 and r.json() == {"success": False, "answer": "", "error": "invalid_request"}
    r = post(client, issued.key, origin="https://other.example", path="/carte/chatbot", json={"question": "a"})
    assert r.status_code == 403 and r.json()["error"] == "origin_not_allowed"


def test_legacy_origin_only_refused_without_flag(env):
    client, port = env
    issue()
    r = post(client, None, path="/carte/chatbot", json={"question": "a"})
    assert r.status_code == 401
    assert r.json() == {"success": False, "answer": "", "error": "missing_key"}
    assert port.requests == []


def test_legacy_origin_only_with_flag_answered_and_limited(env):
    client, _ = env
    issued = issue(limit=5)
    contract.set_legacy_origin_only(key_id=issued.record.key_id, enabled=True, set_by="admin",
                                    rate_limit_per_minute=2, now=NOW)
    for _ in range(2):
        r = post(client, None, path="/carte/chatbot", json={"question": "a"})
        assert r.status_code == 200 and r.headers["access-control-allow-origin"] == ORIGIN
    r = post(client, None, path="/carte/chatbot", json={"question": "a"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert r.json() == {"success": False, "answer": "", "error": "rate_limited"}
