"""Assistant memory per device: round trip, idle expiry, isolation between devices, failures swallowed, codes only."""
import json
import logging

import pytest
from pydantic import ValidationError

from modules.dalila_assistant import memory
from modules.dalila_assistant.routes.base import AssistantState, OfferedChoice
from modules.dalila_assistant.settings import DalilaAssistantSettings, get_dalila_assistant_settings
from modules.dalila_assistant.store import MemoryAssistantStore

DEVICE = "device-0123456789ab"
OTHER_DEVICE = "device-ba9876543210fe"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    memory.reset()
    clock = Clock()
    store = MemoryAssistantStore(clock=clock)
    monkeypatch.setattr(memory, "store", lambda: store)
    yield clock
    memory.reset()


def _ttl() -> int:
    return get_dalila_assistant_settings().ttl_s


def _full_state() -> AssistantState:
    return AssistantState(
        guided_conversation_id="f" * 32, guided_step="ranked", listed_lot_ids=(11, 12, 13),
        focus_zone_code=4, focus_lot_ids=(12,), cursor=1, last_route="lot_facts", language="ar",
        script="arabic")


def test_settings_defaults_and_bounds():
    settings = DalilaAssistantSettings(_env_file=None)
    assert (settings.store, settings.ttl_s, settings.timeout_s) == ("redis", 1800, 0.2)
    DalilaAssistantSettings(_env_file=None, ttl_s=1)
    DalilaAssistantSettings(_env_file=None, ttl_s=86_400)
    for bad in (0, 86_401):
        with pytest.raises(ValidationError):
            DalilaAssistantSettings(_env_file=None, ttl_s=bad)
    with pytest.raises(ValidationError):
        DalilaAssistantSettings(_env_file=None, store="postgres")


def test_first_turn_starts_fresh_with_a_new_id():
    state, conversation_id = memory.begin(DEVICE, None)
    assert state == AssistantState()
    assert len(conversation_id) == 32 and int(conversation_id, 16) >= 0
    assert memory.begin(DEVICE, None)[1] != conversation_id


def test_round_trip():
    state = _full_state()
    _, conversation_id = memory.begin(DEVICE, None)
    memory.save(DEVICE, conversation_id, state)
    again, same_id = memory.begin(DEVICE, conversation_id)
    assert again == state and same_id == conversation_id
    assert isinstance(again.listed_lot_ids, tuple)


def test_unknown_id_gives_a_fresh_state_and_a_new_id():
    state, new_id = memory.begin(DEVICE, "0" * 32)
    assert state == AssistantState() and new_id != "0" * 32


def test_another_device_gets_a_fresh_id():
    conversation_id = "a" * 32
    memory.save(DEVICE, conversation_id, _full_state())
    state, new_id = memory.begin(OTHER_DEVICE, conversation_id)
    assert state == AssistantState() and new_id != conversation_id
    assert memory.begin(DEVICE, conversation_id) == (_full_state(), conversation_id)


def test_expiry_at_ttl_minus_one_and_at_ttl(fresh):
    _, conversation_id = memory.begin(DEVICE, None)
    memory.save(DEVICE, conversation_id, _full_state())
    fresh.now += _ttl() - 1
    assert memory.begin(DEVICE, conversation_id) == (_full_state(), conversation_id)
    fresh.now += 1      # the clock reaches the expiry
    state, new_id = memory.begin(DEVICE, conversation_id)
    assert state == AssistantState() and new_id != conversation_id


def test_save_restarts_the_idle_expiry(fresh):
    _, conversation_id = memory.begin(DEVICE, None)
    memory.save(DEVICE, conversation_id, AssistantState(focus_zone_code=1))
    fresh.now += _ttl() - 1
    memory.save(DEVICE, conversation_id, AssistantState(focus_zone_code=2))
    fresh.now += 2      # past the first expiry, before the second
    assert memory.begin(DEVICE, conversation_id)[0].focus_zone_code == 2


def test_store_failure_gives_a_fresh_state_with_no_exception(monkeypatch, caplog):
    conversation_id = "b" * 32

    class Broken:
        def get(self, key):
            raise ConnectionError("no redis " + key)

        def put(self, key, value, ttl_s):
            raise ConnectionError("no redis " + value)

        def delete(self, key):
            raise ConnectionError("no redis " + key)

    monkeypatch.setattr(memory, "store", lambda: Broken())
    with caplog.at_level(logging.WARNING, logger=memory.__name__):
        state, new_id = memory.begin(DEVICE, conversation_id)
        memory.save(DEVICE, conversation_id, _full_state())
        memory.forget(DEVICE, conversation_id)
    assert state == AssistantState() and new_id != conversation_id
    assert len(caplog.records) == 3
    for record in caplog.records:   # logged without values: no key, no device, no state
        message = record.getMessage()
        assert DEVICE not in message and conversation_id not in message and "ranked" not in message


def test_corrupt_entry_gives_a_fresh_state():
    conversation_id = "c" * 32
    memory.store().put(memory.key(DEVICE, conversation_id), "{not json", _ttl())
    state, new_id = memory.begin(DEVICE, conversation_id)
    assert state == AssistantState() and new_id != conversation_id


def test_bad_ids_are_refused():
    with pytest.raises(ValueError):
        memory.key("short", "d" * 32)
    with pytest.raises(ValueError):
        memory.key(DEVICE, "not-hex")
    state, new_id = memory.begin(DEVICE, "NOT-HEX")
    assert state == AssistantState() and len(new_id) == 32
    memory.save("bad", "d" * 32, _full_state())      # ignored, no exception
    memory.forget("bad", "d" * 32)


def test_forget_removes():
    _, conversation_id = memory.begin(DEVICE, None)
    memory.save(DEVICE, conversation_id, _full_state())
    memory.forget(DEVICE, conversation_id)
    state, new_id = memory.begin(DEVICE, conversation_id)
    assert state == AssistantState() and new_id != conversation_id


def test_offered_choices_round_trip_and_are_bounded():
    offered = tuple(OfferedChoice(key=f"sector:s{i}", labels=("Industrie", "الصناعة")) for i in range(30))
    state = _full_state().model_copy(update={"offered_choices": offered})
    _, conversation_id = memory.begin(DEVICE, None)
    memory.save(DEVICE, conversation_id, state)
    loaded, found = memory.begin(DEVICE, conversation_id)
    assert found == conversation_id and loaded == state and loaded.offered_choices == offered
    assert AssistantState.model_validate_json(state.model_dump_json()) == state
    with pytest.raises(ValidationError):
        AssistantState(offered_choices=offered + (offered[0],))
    with pytest.raises(ValidationError):
        AssistantState.model_validate({"offered_choices": [{"key": "sector:a", "labels": [], "text": "x"}]})


def test_state_refuses_text_fields():
    for field in ("text", "question", "transcript", "query", "reply"):
        with pytest.raises(ValidationError):
            AssistantState.model_validate({field: "je veux un terrain de 5000 m2"})
    with pytest.raises(ValidationError):
        AssistantState.model_validate_json('{"focus_zone_code": 4, "text": "bonjour"}')


def test_stored_json_holds_codes_only_and_no_question_substring():
    question = "Ahmed Ben Salah veut comparer le lot douze avec le suivant a Kasserine"
    _, conversation_id = memory.begin(DEVICE, None)
    memory.save(DEVICE, conversation_id, _full_state())
    raw = memory.store().get(memory.key(DEVICE, conversation_id))
    assert raw is not None
    assert set(json.loads(raw)) == set(AssistantState.model_fields)
    words = [word for word in question.split() if len(word) >= 4]
    for word in words:
        assert word.lower() not in raw.lower()
