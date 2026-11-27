"""identity.session_ref: a keyed reference to the signed-in session; fails closed without a usable key."""
import hashlib
import hmac
import re

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from kernel.config import REPO_ROOT
from modules.identity import contract, passwords
from modules.identity.contract import SESSION_COOKIE, SessionRefKeyMissing
from modules.identity.settings import get_session_ref_settings
from modules.identity.testing import add_account, use_memory_identity

KEY = "k" * 40  # fake test key
OTHER_KEY = "o" * 40  # fake test key


def _set_key(monkeypatch, key: str | None) -> None:
    if key is None:
        monkeypatch.delenv("SESSION_REF_KEY", raising=False)
    else:
        monkeypatch.setenv("SESSION_REF_KEY", key)
    get_session_ref_settings.cache_clear()


@pytest.fixture(autouse=True)
def _fresh_settings():
    get_session_ref_settings.cache_clear()
    yield
    get_session_ref_settings.cache_clear()


def _app() -> FastAPI:
    app = FastAPI()

    @app.get("/probe")
    def probe(request: Request):
        ref = contract.session_ref(request)
        return None if ref is None else ref.model_dump()

    return app


def _client(cookie: str | None = None) -> TestClient:
    client = TestClient(_app(), base_url="https://testserver")
    if cookie is not None:
        client.cookies.set(SESSION_COOKIE, cookie)
    return client


def _login(repo) -> str:
    user, password = add_account(repo, ["afi_agent"])
    return contract.login(user.email, password).token


def _ref(token: str) -> dict | None:
    response = _client(token).get("/probe")
    assert response.status_code == 200
    return response.json()


def test_signed_in_request_has_a_keyed_reference(monkeypatch):
    repo = use_memory_identity(monkeypatch)
    _set_key(monkeypatch, KEY)
    token = _login(repo)
    (stored_hash,) = repo._sessions.keys()
    got = _ref(token)
    assert got["ref"] == hmac.new(KEY.encode(), stored_hash.encode(), hashlib.sha256).hexdigest()
    assert got["key_fp"] == hashlib.sha256(KEY.encode()).hexdigest()[:8]
    assert re.fullmatch(r"[0-9a-f]{64}", got["ref"])


def test_session_ref_is_not_the_token_or_its_hash(monkeypatch):
    repo = use_memory_identity(monkeypatch)
    _set_key(monkeypatch, KEY)
    token = _login(repo)
    got = _ref(token)
    stored_hash = passwords.hash_token(token)
    assert got["ref"] not in (token, stored_hash)
    assert token not in got["ref"] and stored_hash not in got["ref"]
    assert got["key_fp"] not in (token, stored_hash)


def test_anonymous_request_has_none(monkeypatch):
    use_memory_identity(monkeypatch)
    _set_key(monkeypatch, None)
    assert _ref_for_anonymous() is None
    _set_key(monkeypatch, KEY)
    assert _ref_for_anonymous() is None


def _ref_for_anonymous():
    response = _client().get("/probe")
    assert response.status_code == 200
    return response.json()


def test_invalid_or_expired_cookie_has_none(monkeypatch):
    repo = use_memory_identity(monkeypatch)
    _set_key(monkeypatch, KEY)
    assert _ref("not-a-real-token") is None
    token = _login(repo)
    (stored_hash,) = repo._sessions.keys()
    record = repo._sessions[stored_hash]
    repo._sessions[stored_hash] = record.model_copy(update={"expires_at": record.created_at})
    assert _ref(token) is None


def test_two_logins_have_two_references(monkeypatch):
    repo = use_memory_identity(monkeypatch)
    _set_key(monkeypatch, KEY)
    user, password = add_account(repo, ["afi_agent"])
    first = contract.login(user.email, password).token
    second = contract.login(user.email, password).token
    assert _ref(first)["ref"] != _ref(second)["ref"]


def test_same_session_same_reference(monkeypatch):
    repo = use_memory_identity(monkeypatch)
    _set_key(monkeypatch, KEY)
    token = _login(repo)
    assert _ref(token) == _ref(token)


def test_two_keys_give_two_references_and_two_fingerprints(monkeypatch):
    repo = use_memory_identity(monkeypatch)
    token = _login(repo)
    _set_key(monkeypatch, KEY)
    one = _ref(token)
    _set_key(monkeypatch, OTHER_KEY)
    two = _ref(token)
    assert one["ref"] != two["ref"]
    assert one["key_fp"] != two["key_fp"]


@pytest.mark.parametrize("key", [None, "", "   ", "short"])
def test_missing_key_refuses_signed_in_request(monkeypatch, key):
    repo = use_memory_identity(monkeypatch)
    _set_key(monkeypatch, key)
    token = _login(repo)
    client = TestClient(_app(), base_url="https://testserver", raise_server_exceptions=True)
    client.cookies.set(SESSION_COOKIE, token)
    with pytest.raises(SessionRefKeyMissing):
        client.get("/probe")


def test_key_of_31_characters_is_refused_and_32_accepted(monkeypatch):
    repo = use_memory_identity(monkeypatch)
    token = _login(repo)
    _set_key(monkeypatch, "a" * 31)
    client = _client(token)
    with pytest.raises(SessionRefKeyMissing):
        client.get("/probe")
    _set_key(monkeypatch, "a" * 32)
    assert _ref(token)["key_fp"] == hashlib.sha256(b"a" * 32).hexdigest()[:8]


def test_session_ref_key_is_documented_and_empty():
    env_example_file = REPO_ROOT / ".env.example"
    if not (REPO_ROOT / ".git").exists() or not env_example_file.is_file():
        # the platform image does not ship the repository's template: nothing to check there
        return
    assert re.search(r"^SESSION_REF_KEY=$", env_example_file.read_text(encoding="utf-8"), re.MULTILINE)
