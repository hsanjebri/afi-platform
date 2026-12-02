"""The hands-free session route (#91): who may ask, what the token grants, and that nothing is cached or read from the body."""
import base64
import json

import pytest
from fastapi.testclient import TestClient

from app.api import app
from modules.identity.contract import ROLES
from modules.identity.testing import signed_in_client
from modules.voice.settings import get_voice_settings

SECRET = "route-test-secret-" + "y" * 20


@pytest.fixture(autouse=True)
def _livekit(monkeypatch):
    monkeypatch.setenv("VOICE_LIVEKIT_URL", "wss://livekit.example.test")
    monkeypatch.setenv("VOICE_LIVEKIT_API_KEY", "APIroutekey")
    monkeypatch.setenv("VOICE_LIVEKIT_API_SECRET", SECRET)
    for name in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"):
        monkeypatch.delenv(name, raising=False)
    get_voice_settings.cache_clear()
    yield
    get_voice_settings.cache_clear()


def _claims(token: str) -> dict:
    body = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


def test_director_general_gets_a_session(monkeypatch):
    client, user = signed_in_client(app, monkeypatch, ["director_general"])
    r = client.post("/voice/session")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"token", "url", "room", "expires_at"}
    assert body["url"] == "wss://livekit.example.test" and body["room"].startswith("rassed-dg-")
    claims = _claims(body["token"])
    assert claims["sub"] == user.id and claims["video"]["room"] == body["room"]
    assert claims["video"]["canPublishSources"] == ["microphone"]
    assert claims["attributes"] == {"roles": "director_general"}


def test_response_is_no_store_and_never_holds_the_secret(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    r = client.post("/voice/session")
    assert r.headers["cache-control"] == "no-store"
    assert SECRET not in r.text


@pytest.mark.parametrize("role", [role for role in ROLES if role != "director_general"])
def test_every_other_role_is_forbidden(monkeypatch, role):
    client, _ = signed_in_client(app, monkeypatch, [role])
    assert client.post("/voice/session").status_code == 403


def test_a_non_director_general_with_a_second_role_is_forbidden(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["procurement_officer", "committee_secretariat"])
    assert client.post("/voice/session").status_code == 403


def test_without_a_session_it_is_401():
    assert TestClient(app).post("/voice/session").status_code == 401


@pytest.mark.parametrize("payload", [{"level": "public"}, {"level": "internal", "room": "dalila-x", "roles": ["x"]}])
def test_a_body_is_ignored_and_cannot_change_the_token(monkeypatch, payload):
    client, user = signed_in_client(app, monkeypatch, ["director_general"])
    plain = client.post("/voice/session").json()
    r = client.post("/voice/session", json=payload)
    assert r.status_code == 200
    assert r.json()["room"] == plain["room"]
    claims = _claims(r.json()["token"])
    assert claims["video"]["room"].startswith("rassed-dg-") and claims["attributes"] == {"roles": "director_general"}
    assert "level" not in claims and "level" not in r.json()


def test_a_query_string_level_is_ignored(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    assert client.post("/voice/session?level=public&room=other").json()["room"].startswith("rassed-dg-")


def test_not_configured_is_503_and_names_no_value(monkeypatch):
    monkeypatch.setenv("VOICE_LIVEKIT_API_SECRET", "")
    get_voice_settings.cache_clear()
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    r = client.post("/voice/session")
    assert r.status_code == 503 and r.headers["cache-control"] == "no-store"
    assert SECRET not in r.text and "APIroutekey" not in r.text


def test_the_route_is_in_the_access_table():
    from app.access import POLICY, VOICE_USERS
    assert POLICY[("POST", "/voice/session")] == VOICE_USERS == frozenset({"director_general"})
