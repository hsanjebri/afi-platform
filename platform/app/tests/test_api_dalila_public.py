"""The integrator routes: its own key, its domain, its quota, REST and a real SSE frame."""
import json

import pytest
from fastapi.testclient import TestClient

from app.access import POLICY, api_routes
from app.api import app
from modules.dalila_api import service
from modules.identity import contract
from modules.identity.contract import IntegratorPolicy
from modules.identity.testing import issue_integrator_key, use_memory_identity

PATH = "/v1/dalila/conversation"
DOMAIN = "integrator.example"
ORIGIN = f"https://{DOMAIN}"
DEVICE = "device-0123456789ab"
BODY = {"device_id": DEVICE, "text": "bonjour"}


@pytest.fixture(autouse=True)
def _reset_limiter():
    service._reset_for_tests()
    yield
    service._reset_for_tests()


@pytest.fixture
def repo(monkeypatch):
    return use_memory_identity(monkeypatch)


def issue(repo, *, domains=(DOMAIN,), allow_no_origin=True, rate=60, scopes=("conversation",)):
    return issue_integrator_key(repo, policy=IntegratorPolicy(
        domains=list(domains), allow_no_origin=allow_no_origin, rate_per_minute=rate, scopes=list(scopes)))


def headers(issued, origin: str | None = ORIGIN) -> dict:
    found = {"Authorization": f"Bearer {issued.key}"}
    if origin is not None:
        found["Origin"] = origin
    return found


def client() -> TestClient:
    return TestClient(app, base_url="https://testserver")


def test_two_integrators_call_with_their_own_key(repo):
    alpha, beta = issue(repo), issue(repo)
    for issued in (alpha, beta):
        response = client().post(PATH, json=BODY, headers=headers(issued))
        assert response.status_code == 200, response.text
        assert response.json()["step"] == "governorate"


def test_the_same_body_without_a_key_is_401(repo):
    response = client().post(PATH, json=BODY)
    assert response.status_code == 401
    assert response.json() == {"error": "no_key"}
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_an_unknown_key_is_401(repo):
    response = client().post(PATH, json=BODY, headers={"Authorization": "Bearer dik_" + "b" * 12 + "_" + "s" * 43})
    assert response.status_code == 401
    assert response.json() == {"error": "bad_key"}


def test_a_wrong_origin_is_403(repo):
    issued = issue(repo)
    response = client().post(PATH, json=BODY, headers=headers(issued, "https://evil.example"))
    assert response.status_code == 403
    assert response.json() == {"error": "wrong_domain"}


def test_a_missing_origin_is_403_unless_the_key_allows_it(repo):
    strict = issue(repo, allow_no_origin=False)
    response = client().post(PATH, json=BODY, headers=headers(strict, None))
    assert response.status_code == 403 and response.json() == {"error": "missing_origin"}
    permissive = issue(repo, allow_no_origin=True)
    assert client().post(PATH, json=BODY, headers=headers(permissive, None)).status_code == 200


def test_a_missing_scope_is_403(repo):
    issued = issue(repo, scopes=("mcp",))
    response = client().post(PATH, json=BODY, headers=headers(issued))
    assert response.status_code == 403 and response.json() == {"error": "scope"}


def test_the_quota_is_429_with_a_retry_after_header(repo):
    issued = issue(repo, rate=1)
    assert client().post(PATH, json=BODY, headers=headers(issued)).status_code == 200
    response = client().post(PATH, json=BODY, headers=headers(issued))
    assert response.status_code == 429
    body = response.json()
    assert body["error"] == "rate_limited" and isinstance(body["retry_after"], int) and body["retry_after"] >= 1
    assert response.headers["Retry-After"] == str(body["retry_after"])


def test_an_invalid_body_is_422_and_never_a_500(repo):
    issued = issue(repo)
    response = client().post(PATH, json={"device_id": DEVICE}, headers=headers(issued))
    assert response.status_code == 422
    response = client().post(PATH, json={**BODY, "surprise": True}, headers=headers(issued))
    assert response.status_code == 422  # extra="forbid"


def test_a_revoked_key_is_refused_on_the_next_turn(repo):
    issued = issue(repo)
    assert client().post(PATH, json=BODY, headers=headers(issued)).status_code == 200
    contract.revoke_api_key(issued.client.id, revoked_by="admin", repo=repo)
    assert client().post(PATH, json=BODY, headers=headers(issued)).status_code == 401


def test_resume_and_forget_round_trip(repo):
    issued = issue(repo)
    first = client().post(PATH, json=BODY, headers=headers(issued)).json()
    resumed = client().post(f"{PATH}/resume", headers=headers(issued), json={
        "device_id": DEVICE, "conversation_id": first["conversation_id"]})
    assert resumed.status_code == 200 and resumed.json()["conversation_id"] == first["conversation_id"]
    erased = client().delete(f"{PATH}/{first['conversation_id']}",
                             headers={**headers(issued), "X-Device-Id": DEVICE})
    assert erased.status_code == 204


def test_the_sse_stream_really_is_event_stream(repo):
    issued = issue(repo)
    with client().stream("POST", f"{PATH}/stream", json=BODY, headers=headers(issued)) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-store"
        raw = "".join(response.iter_text())
    frames = [frame for frame in raw.split("\n\n") if frame.strip()]
    parsed = []
    for frame in frames:
        lines = frame.splitlines()
        assert lines[0].startswith("event: ") and lines[1].startswith("data: ")
        parsed.append((lines[0][len("event: "):], json.loads(lines[1][len("data: "):])))
    assert [name for name, _ in parsed][0] == "meta"
    assert [name for name, _ in parsed][-1] == "done"
    reply = next(data for name, data in parsed if name == "reply")
    deltas = [data["text"] for name, data in parsed if name == "delta"]
    assert "".join(deltas) == reply["text"]


def test_the_stream_reply_matches_the_rest_reply(repo):
    issued = issue(repo)
    streamed_raw = client().post(f"{PATH}/stream", json=BODY, headers=headers(issued)).text
    streamed = next(json.loads(line[len("data: "):]) for line in streamed_raw.splitlines()
                    if line.startswith("data: ") and '"conversation_id"' in line and '"tags"' in line)
    rest = client().post(PATH, json={**BODY, "device_id": "device-ba9876543210fe"}, headers=headers(issued)).json()
    assert streamed["conversation_id"] != rest["conversation_id"]
    streamed.pop("conversation_id")
    rest.pop("conversation_id")
    assert streamed == rest


def test_a_model_failure_is_503_and_never_500(repo, monkeypatch):
    issued = issue(repo)

    def boom(client, request):
        raise RuntimeError("the model is down")

    monkeypatch.setattr("modules.dalila_api.contract.converse", boom)
    response = client().post(PATH, json=BODY, headers=headers(issued))
    assert response.status_code == 503
    assert response.json() == {"error": "answer_unavailable"}


def test_staff_routes_stay_guarded():
    assert client().get("/tenders").status_code == 401


def test_every_v1_dalila_route_is_in_the_policy():
    routes = {key for key in api_routes(app.routes) if key[1].startswith("/v1/dalila/")}
    assert routes and routes <= set(POLICY)
    assert all(POLICY[key] == "public" for key in routes)
