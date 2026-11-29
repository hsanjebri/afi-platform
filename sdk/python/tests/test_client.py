"""The Python SDK against the real app: a call, a 401, a 429, a full stream and a cut stream."""
import asyncio

import httpx
import pytest

from app.api import app
from dalila_client import DalilaClient, DalilaError, RateLimited
from modules.dalila_api import service
from modules.identity.contract import IntegratorPolicy
from modules.identity.testing import issue_integrator_key, use_memory_identity

DEVICE = "device-0123456789ab"
OTHER_DEVICE = "device-ba9876543210fe"
ORIGIN = "https://integrator.example"


class SyncASGITransport(httpx.BaseTransport):
    """The real ASGI app behind a synchronous transport: httpx.ASGITransport is async-only."""

    def __init__(self, asgi_app) -> None:
        self._asgi = httpx.ASGITransport(app=asgi_app)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        async def run() -> httpx.Response:
            response = await self._asgi.handle_async_request(request)
            body = await response.aread()
            return httpx.Response(response.status_code, headers=response.headers, content=body,
                                  extensions=response.extensions)

        return asyncio.run(run())


class CutStream(httpx.SyncByteStream):
    def __iter__(self):
        yield b'event: meta\ndata: {"step": "governorate"}\n\n'
        raise httpx.ReadError("connection cut")


class CutTransport(httpx.BaseTransport):
    def handle_request(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=CutStream())


@pytest.fixture(autouse=True)
def _reset_limiter():
    service._reset_for_tests()
    yield
    service._reset_for_tests()


@pytest.fixture
def repo(monkeypatch):
    return use_memory_identity(monkeypatch)


def issue(repo, *, rate=60, scopes=("conversation",)):
    return issue_integrator_key(repo, policy=IntegratorPolicy(
        domains=["integrator.example"], allow_no_origin=True, rate_per_minute=rate, scopes=list(scopes)))


def client(issued, transport=None) -> DalilaClient:
    return DalilaClient(issued.key, base_url="https://testserver", origin=ORIGIN,
                        transport=transport or SyncASGITransport(app))


def test_a_conversation_call(repo):
    issued = issue(repo)
    with client(issued) as sdk:
        reply = sdk.converse({"device_id": DEVICE, "text": "bonjour"})
    assert reply.step == "governorate" and len(reply.conversation_id) == 32


def test_a_bad_key_is_401(repo):
    issued = issue(repo)
    with client(issued) as sdk:
        sdk._http.headers["Authorization"] = "Bearer dik_" + issued.client.id + "_" + "z" * 43
        with pytest.raises(DalilaError) as caught:
            sdk.converse({"device_id": DEVICE, "text": "bonjour"})
    assert caught.value.status_code == 401 and caught.value.code == "bad_key"


def test_a_spent_quota_is_rate_limited(repo):
    issued = issue(repo, rate=1)
    with client(issued) as sdk:
        sdk.converse({"device_id": DEVICE, "text": "bonjour"})
        with pytest.raises(RateLimited) as caught:
            sdk.converse({"device_id": DEVICE, "text": "bonjour"})
    assert caught.value.status_code == 429
    assert isinstance(caught.value.retry_after, int) and caught.value.retry_after >= 1


def test_a_missing_scope_is_403(repo):
    issued = issue(repo, scopes=("mcp",))
    with client(issued) as sdk:
        with pytest.raises(DalilaError) as caught:
            sdk.converse({"device_id": DEVICE, "text": "bonjour"})
    assert caught.value.code == "scope" and caught.value.status_code == 403


def test_the_key_can_come_from_the_environment(repo, monkeypatch):
    issued = issue(repo)
    monkeypatch.setenv("DALILA_API_KEY", issued.key)
    with DalilaClient(base_url="https://testserver", origin=ORIGIN, transport=SyncASGITransport(app)) as sdk:
        assert sdk.converse({"device_id": DEVICE, "text": "bonjour"}).step == "governorate"


def test_the_key_is_never_in_an_error_message(repo):
    issued = issue(repo, scopes=("mcp",))
    with client(issued) as sdk:
        with pytest.raises(DalilaError) as caught:
            sdk.converse({"device_id": DEVICE, "text": "bonjour"})
    assert issued.key not in str(caught.value) and issued.key.split("_", 2)[2] not in str(caught.value)


def test_a_full_stream(repo):
    issued = issue(repo)
    with client(issued) as sdk:
        events = list(sdk.stream({"device_id": DEVICE, "text": "bonjour"}))
    names = [event.event for event in events]
    assert names[0] == "meta" and names[-1] == "done" and names.count("reply") == 1
    reply = next(event.data for event in events if event.event == "reply")
    assert reply["text"] and "".join(e.data["text"] for e in events if e.event == "delta") == reply["text"]


def test_a_cut_stream_raises_and_fabricates_no_done(repo):
    issued = issue(repo)
    seen = []
    with client(issued, CutTransport()) as sdk:
        with pytest.raises(httpx.HTTPError):
            for event in sdk.stream({"device_id": DEVICE, "text": "bonjour"}):
                seen.append(event.event)
    assert seen == ["meta"]


def test_forget(repo):
    issued = issue(repo)
    with client(issued) as sdk:
        first = sdk.converse({"device_id": DEVICE, "text": "bonjour"})
        sdk.forget(DEVICE, first.conversation_id)
        resumed = sdk.resume({"device_id": DEVICE, "conversation_id": first.conversation_id})
    assert resumed.conversation_id != first.conversation_id
