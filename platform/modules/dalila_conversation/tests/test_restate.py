"""Refusals that keep the state: an unclear surface, an unknown button, a button of another step."""
import pytest

from modules.dalila_conversation import memory, service
from modules.dalila_conversation.contract import ConverseRequest, DialogueState
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, world
from modules.dalila_conversation.texts import TEXTS

AREA_STATE = DialogueState(step="area", governorate_id=10, zone_code=1, language="fr", script="latin")


@pytest.fixture(autouse=True)
def fresh_memory(monkeypatch):
    memory.reset()
    memory.save(DEVICE, "c" * 32, AREA_STATE)
    yield
    memory.reset()


def ask(monkeypatch, *, text: str | None = None, choice: str | None = None, conversation_id: str = "c" * 32):
    with using(world()):
        return service.converse(ConverseRequest(device_id=DEVICE, conversation_id=conversation_id, text=text,
                                                choice=choice))


def stored(conversation_id: str = "c" * 32) -> DialogueState:
    return memory.begin(DEVICE, conversation_id)[0]


@pytest.mark.parametrize("text", ["5,5 ha", "5000 ou 6000", "hectares", "0", "50 000 000"])
def test_unclear_area_keeps_state(monkeypatch, text):
    calls = stub_agent(monkeypatch)
    reply = ask(monkeypatch, text=text)
    assert (reply.outcome, reply.step) == ("restate", "area")
    assert reply.text == TEXTS["restate_area"]["fr"]
    assert stored() == AREA_STATE
    assert calls["count"] == 0      # no model call, no tool call


def test_unknown_choice_key_restates(monkeypatch):
    stub_agent(monkeypatch)
    memory.save(DEVICE, "d" * 32, DialogueState(step="governorate", language="fr", script="latin"))
    reply = ask(monkeypatch, choice="governorate:99", conversation_id="d" * 32)
    assert (reply.outcome, reply.step) == ("restate", "governorate")
    assert {option.key for option in reply.choices} == {"governorate:10", "governorate:20"}
    assert stored("d" * 32).step == "governorate"


def test_choice_from_another_step_restates(monkeypatch):
    stub_agent(monkeypatch)
    # a zone button sent while the flow waits for a surface
    reply = ask(monkeypatch, choice="zone:2")
    assert (reply.outcome, reply.step) == ("restate", "area")
    assert [option.key for option in reply.choices] == ["flow:restart"]
    assert stored() == AREA_STATE


def test_a_lot_the_reply_did_not_show_restates(monkeypatch):
    stub_agent(monkeypatch)
    memory.save(DEVICE, "e" * 32, DialogueState(step="ranked", governorate_id=10, zone_code=1,
                                                shown_lot_ids=(1002, 1004, 1003), language="fr", script="latin"))
    reply = ask(monkeypatch, choice="lot:9999", conversation_id="e" * 32)
    assert (reply.outcome, reply.step) == ("restate", "ranked")
    assert stored("e" * 32).step == "ranked"


def test_restart_from_any_step_clears_the_state(monkeypatch):
    stub_agent(monkeypatch)
    memory.save(DEVICE, "f" * 32, DialogueState(step="area", governorate_id=10, zone_code=1, language="ar",
                                                script="arabic"))
    reply = ask(monkeypatch, choice="flow:restart", conversation_id="f" * 32)
    assert (reply.outcome, reply.step) == ("question", "governorate")
    assert stored("f" * 32) == DialogueState(language="ar", script="arabic")
