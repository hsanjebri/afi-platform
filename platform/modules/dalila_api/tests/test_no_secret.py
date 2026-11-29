"""No secret and no personal data leave: no key in logs or refusals, no phone/CIN to a model or an event."""
import json
import logging

import pytest

from kernel.ratelimit import MemoryLimiter
from modules.dalila_api import service
from modules.dalila_api.contract import AccessRefusal
from modules.dalila_api.models import ConverseRequest
from modules.dalila_api.tests.api_helpers import (
    DEVICE, api_client, api_key, install_identity, stub_agent, using, world,
)

PHONE = "+216 98 765 432"
CIN = "09876543"


class Clock:
    def __call__(self) -> float:
        return 1_800_000_000


@pytest.fixture(autouse=True)
def _reset():
    service._reset_for_tests()
    yield
    service._reset_for_tests()


def test_the_key_never_reaches_the_logs_or_a_refusal(monkeypatch, caplog):
    client = api_client()
    install_identity(monkeypatch, client)
    monkeypatch.setattr(service, "limiter", lambda: MemoryLimiter(Clock()))
    with caplog.at_level(logging.INFO):
        service.authorize(api_key(client), "https://integrator.example")
        with pytest.raises(AccessRefusal) as caught:
            service.authorize(api_key(client), "https://evil.example")
    assert api_key(client) not in caplog.text
    assert api_key(client).split("_", 2)[2] not in caplog.text
    assert api_key(client) not in str(caught.value)
    assert caught.value.code == "wrong_domain"


def _pick(reply, value: int):
    return next((option.key for option in reply.choices if option.value == value), reply.choices[0].key)


def test_personal_data_never_reaches_the_model(monkeypatch):
    with using(world()):
        calls = stub_agent(monkeypatch, text="Voici les lots les plus proches de votre demande.")
        client = api_client()
        reply = service.converse(client, ConverseRequest(device_id=DEVICE, text=f"mon numéro {PHONE}, CIN {CIN}"))
        reply = service.converse(client, ConverseRequest(
            device_id=DEVICE, conversation_id=reply.conversation_id, choice=_pick(reply, 10)))
        reply = service.converse(client, ConverseRequest(
            device_id=DEVICE, conversation_id=reply.conversation_id, choice=_pick(reply, 1)))
        assert reply.step == "area"
        service.converse(client, ConverseRequest(device_id=DEVICE, conversation_id=reply.conversation_id,
                                                 text="5000"))
        assert calls["count"] == 1  # the model ran for the ranking only
        seen = json.dumps([{"question": request.question, "context": request.context}
                           for request in calls["requests"]], default=str)
        assert PHONE not in seen and CIN not in seen


def test_the_user_text_never_comes_back_in_an_event(monkeypatch):
    client = api_client()
    events = list(service.stream(client, ConverseRequest(
        device_id=DEVICE, text=f"appelez-moi {PHONE} ({CIN})")))
    streamed = json.dumps([event.data for event in events], ensure_ascii=False)
    assert PHONE not in streamed and CIN not in streamed
    assert events[-1].event == "done"
