"""Memory per device: idle expiry, isolation between devices, failures swallowed, no text ever stored."""
import json

import pytest

from modules.dalila_conversation import memory
from modules.dalila_conversation.contract import DialogueState
from modules.dalila_conversation.settings import get_dalila_conversation_settings
from modules.dalila_conversation.store import MemoryDialogueStore


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    memory.reset()
    clock = Clock()
    store = MemoryDialogueStore(clock=clock)
    monkeypatch.setattr(memory, "store", lambda: store)
    yield clock
    memory.reset()


def _ttl() -> int:
    return get_dalila_conversation_settings().ttl_s


def test_an_unknown_conversation_starts_fresh():
    state, conversation_id = memory.begin("device-0123456789ab", None)
    assert state == DialogueState()
    assert len(conversation_id) == 32 and int(conversation_id, 16) >= 0


def test_a_saved_state_comes_back(fresh):
    state = DialogueState(step="zone", governorate_id=10, language="ar", script="arabic")
    _, conversation_id = memory.begin("device-0123456789ab", None)
    memory.save("device-0123456789ab", conversation_id, state)
    again, same_id = memory.begin("device-0123456789ab", conversation_id)
    assert again == state and same_id == conversation_id


def test_idle_expiry_exactly_at_ttl(fresh):
    device = "device-0123456789ab"
    _, conversation_id = memory.begin(device, None)
    memory.save(device, conversation_id, DialogueState(step="zone", governorate_id=10))
    fresh.now += _ttl() - 0.001
    assert memory.begin(device, conversation_id)[0].step == "zone"
    fresh.now += 0.001      # the clock reaches the expiry
    state, new_id = memory.begin(device, conversation_id)
    assert state == DialogueState() and new_id != conversation_id


def test_put_restarts_expiry(fresh):
    device = "device-0123456789ab"
    _, conversation_id = memory.begin(device, None)
    memory.save(device, conversation_id, DialogueState(step="zone", governorate_id=10))
    fresh.now += _ttl() - 1
    memory.save(device, conversation_id, DialogueState(step="area", governorate_id=10))
    fresh.now += 2      # past the first expiry, before the second
    assert memory.begin(device, conversation_id)[0].step == "area"


def test_other_device_cannot_read(fresh):
    conversation_id = "a" * 32
    memory.save("device-0123456789ab", conversation_id, DialogueState(step="zone", governorate_id=10))
    state, new_id = memory.begin("device-ba9876543210fe", conversation_id)
    assert state == DialogueState() and new_id != conversation_id


def test_store_failure_swallowed(monkeypatch):
    device = "device-0123456789ab"
    conversation_id = "b" * 32

    class Broken:
        def get(self, key):
            raise ConnectionError("no redis")

        def put(self, key, value, ttl_s):
            raise ConnectionError("no redis")

        def delete(self, key):
            raise ConnectionError("no redis")

    monkeypatch.setattr(memory, "store", lambda: Broken())
    state, new_id = memory.begin(device, conversation_id)
    assert state == DialogueState() and new_id != conversation_id
    memory.save(device, conversation_id, DialogueState(step="zone", governorate_id=10))
    memory.forget(device, conversation_id)


def test_corrupt_entry_gives_fresh_state(fresh):
    device = "device-0123456789ab"
    conversation_id = "c" * 32
    memory.store().put(memory.key(device, conversation_id), "{not json", _ttl())
    state, new_id = memory.begin(device, conversation_id)
    assert state == DialogueState() and new_id != conversation_id


def test_unknown_keys_are_refused_by_key():
    with pytest.raises(ValueError):
        memory.key("short", "d" * 32)
    with pytest.raises(ValueError):
        memory.key("device-0123456789ab", "not-hex")


def test_forget_removes(fresh):
    device = "device-0123456789ab"
    _, conversation_id = memory.begin(device, None)
    memory.save(device, conversation_id, DialogueState(step="zone", governorate_id=10))
    memory.forget(device, conversation_id)
    assert memory.begin(device, conversation_id)[0] == DialogueState()


def test_only_state_stored_no_text(fresh):
    device = "device-0123456789ab"
    _, conversation_id = memory.begin(device, None)
    memory.save(device, conversation_id, DialogueState(step="area", governorate_id=10, zone_code=2))
    raw = memory.store().get(memory.key(device, conversation_id))
    assert raw is not None
    assert set(json.loads(raw)) == set(DialogueState.model_fields)
    assert "Ahmed" not in raw and "5000" not in raw.split('"requested_area"')[0]


def test_resume_refreshes_idle_expiry(fresh):
    from modules.dalila_conversation import service
    from modules.dalila_conversation.contract import ResumeRequest

    device = "device-0123456789ab"
    conversation_id = "e" * 32
    memory.save(device, conversation_id, DialogueState(step="area", governorate_id=10, zone_code=1))
    fresh.now += _ttl() - 0.001
    reply = service.resume(ResumeRequest(device_id=device, conversation_id=conversation_id))
    assert reply.step == "area"
    fresh.now += 0.002      # past the first expiry, before the one the resume wrote
    state, same_id = memory.begin(device, conversation_id)
    assert (state.step, same_id) == ("area", conversation_id)
