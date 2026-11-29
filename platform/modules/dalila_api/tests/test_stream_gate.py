"""The SSE stream replays only the validated reply: gated text never appears, order is fixed, failures are typed."""
import json

import pytest

from modules.dalila_api import service
from modules.dalila_api.models import ConverseReply, ConverseRequest
from modules.dalila_api.tests.api_helpers import (
    DEVICE, OTHER_DEVICE, api_client, stub_agent, using, world,
)

ADVERSARIAL = "Le lot retenu fait 4 000 m2."


@pytest.fixture
def dalila_world():
    with using(world()) as fake:
        yield fake


def _pick(reply, value: int):
    return next((option.key for option in reply.choices if option.value == value), reply.choices[0].key)


def advance_to_area(client, device: str) -> str:
    reply = service.converse(client, ConverseRequest(device_id=device, text="bonjour"))
    reply = service.converse(client, ConverseRequest(
        device_id=device, conversation_id=reply.conversation_id, choice=_pick(reply, 10)))
    reply = service.converse(client, ConverseRequest(
        device_id=device, conversation_id=reply.conversation_id, choice=_pick(reply, 1)))
    assert reply.step == "area", reply.step
    return reply.conversation_id


def events_of(client, device: str, conversation_id: str):
    return list(service.stream(client, ConverseRequest(
        device_id=device, conversation_id=conversation_id, text="5000")))


def reply_event(events) -> dict:
    found = [event for event in events if event.event == "reply"]
    assert len(found) == 1
    return found[0].data


def test_gated_model_text_never_appears_in_any_event(monkeypatch, dalila_world):
    stub_agent(monkeypatch, text=ADVERSARIAL)
    client = api_client()
    conversation_id = advance_to_area(client, DEVICE)

    events = events_of(client, DEVICE, conversation_id)
    streamed = json.dumps([event.data for event in events], ensure_ascii=False)
    assert "4 000 m2" not in streamed
    reply = reply_event(events)
    assert reply["model_written"] is False
    assert reply["grounding_problems"]


def test_event_order_and_deltas_rebuild_the_reply(monkeypatch, dalila_world):
    stub_agent(monkeypatch, text="Voici les lots les plus proches de votre demande.")
    client = api_client()
    conversation_id = advance_to_area(client, OTHER_DEVICE)

    events = events_of(client, OTHER_DEVICE, conversation_id)
    order = [event.event for event in events]
    assert order[0] == "meta" and order[-1] == "done" and order.count("reply") == 1
    deltas = [event.data["text"] for event in events if event.event == "delta"]
    reply = reply_event(events)
    assert "".join(deltas) == reply["text"]
    assert events[0].data["conversation_id"] == reply["conversation_id"]


def test_the_streamed_reply_equals_the_rest_reply(monkeypatch, dalila_world):
    stub_agent(monkeypatch, text="Voici les lots les plus proches de votre demande.")
    client = api_client()
    first = advance_to_area(client, DEVICE)
    second = advance_to_area(client, OTHER_DEVICE)

    streamed = reply_event(events_of(client, DEVICE, first))
    rest = service.converse(client, ConverseRequest(
        device_id=OTHER_DEVICE, conversation_id=second, text="5000")).model_dump(mode="json")
    streamed.pop("conversation_id")
    rest.pop("conversation_id")
    assert streamed == rest


def test_a_mid_stream_failure_ends_with_a_typed_error(monkeypatch):
    expected = ConverseReply(conversation_id="c" * 32, step="ranked", text="Voici les lots.", language="fr",
                             outcome="ranked", model_written=False)
    monkeypatch.setattr(service.conversation, "converse", lambda request: expected)

    def broken(text, size):
        yield text[:2]
        raise RuntimeError("raw model text and a secret")

    monkeypatch.setattr(service, "_chunks", broken)
    events = list(service.stream(api_client(), ConverseRequest(device_id=DEVICE, text="bonjour")))
    assert events[0].event == "meta"
    assert events[-1].event == "error"
    assert events[-1].data == {"code": "stream_failed"}
    assert "secret" not in json.dumps([event.data for event in events])
