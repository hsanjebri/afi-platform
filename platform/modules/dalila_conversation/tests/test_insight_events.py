"""Events published for the insights engine: codes only, one per turn, one per search, never an error to the visitor."""
import hashlib
import json

import pytest

from kernel.events import bus
from modules.dalila_conversation import insight_events, memory, service
from modules.dalila_conversation.contract import (
    AREA_BANDS, INSIGHT_EVENTS, ConverseRequest, DialogueState, ResumeRequest,
)
from modules.dalila_conversation.tests.conversation_helpers import (
    ANOTHER_DEVICE, DEVICE, stub_agent, using, world,
)
from modules.identity import contract as identity
from modules.identity.contract import SessionRef, SessionRefKeyMissing

FP = "abcd1234"  # fake key fingerprint
SENTINEL = "SENTINEL-TEXT-7731"
SESSION_KEYS = {"session_ref", "session_key_fp", "actor_kind"}
TURN_KEYS = {"step", "outcome", "language", "channel"} | SESSION_KEYS
SEARCH_KEYS = {"governorate_id", "zone_code", "sector", "area_band", "outcome", "candidates"} | SESSION_KEYS
CONVERSATION = "c" * 32
OTHER_CONVERSATION = "d" * 32


def fake_ref(conversation_id: str) -> SessionRef:
    """Stands for the keyed reference of `identity` (its own tests cover the HMAC): stable per conversation."""
    return SessionRef(ref=hashlib.sha256(("test:" + conversation_id).encode()).hexdigest(), key_fp=FP)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(identity, "visitor_session_ref", fake_ref)
    memory.reset()
    yield
    memory.reset()


@pytest.fixture
def seen():
    got: list = []
    for name in INSIGHT_EVENTS:
        bus.subscribe(name, got.append)
    yield got
    for name in INSIGHT_EVENTS:
        bus.unsubscribe(name, got.append)


@pytest.fixture
def world_used(monkeypatch):
    stub_agent(monkeypatch)
    with using(world()):
        yield


def named(seen, name):
    return [event for event in seen if event.name == name]


def seed(state: DialogueState, conversation_id: str = CONVERSATION, device_id: str = DEVICE) -> None:
    memory.save(device_id, conversation_id, state)


def turn(*, conversation_id: str = CONVERSATION, device_id: str = DEVICE, **fields):
    return service.converse(ConverseRequest(device_id=device_id, conversation_id=conversation_id, **fields))


def at_area(zone_code: int = 1, governorate_id: int = 10) -> DialogueState:
    return DialogueState(step="area", governorate_id=governorate_id, zone_code=zone_code)


def test_each_turn_publishes_one_turn_event(seen, world_used):
    reply = turn(choice="governorate:10")
    (event,) = seen
    assert event.name == "dalila_conversation.turn_completed" and event.source == "dalila_conversation"
    assert (event.payload["step"], event.payload["outcome"], event.payload["language"]) == (
        reply.step, reply.outcome, "fr")
    assert named(seen, "dalila_conversation.search_completed") == []
    turn(conversation_id=reply.conversation_id, choice="zone:1")
    assert len(named(seen, "dalila_conversation.turn_completed")) == 2


def test_payload_keys_are_allowlisted_codes_only(seen, world_used):
    seed(at_area())
    turn(text="5000")
    turn_event, = named(seen, "dalila_conversation.turn_completed")
    search_event, = named(seen, "dalila_conversation.search_completed")
    assert set(turn_event.payload) == TURN_KEYS
    assert set(search_event.payload) == SEARCH_KEYS
    assert search_event.payload["governorate_id"] == 10 and search_event.payload["zone_code"] == 1
    assert search_event.payload["outcome"] == "ranked" and search_event.payload["candidates"] == 4
    assert search_event.payload["area_band"] in AREA_BANDS


def test_typed_text_never_in_payload(seen, world_used):
    reply = turn(text=SENTINEL)                                                      # wrong step: restated
    assert reply.outcome == "restate"
    seed(at_area())
    turn(text=f"{SENTINEL} 5000 m2")
    seed(at_area())
    turn(text="5000")
    assert seen
    for event in seen:
        assert SENTINEL not in json.dumps(event.payload)


def test_raw_area_never_in_payload(seen, world_used):
    seed(at_area())
    turn(text="4321")
    (search,) = named(seen, "dalila_conversation.search_completed")
    assert search.payload["area_band"] == "1000_4999"
    for event in seen:
        assert "4321" not in json.dumps(event.payload)
        assert "requested_area" not in event.payload


def test_device_and_conversation_ids_absent(seen, world_used):
    seed(at_area())
    turn(text="5000")
    seed(at_area(), OTHER_CONVERSATION, ANOTHER_DEVICE)
    turn(conversation_id=OTHER_CONVERSATION, device_id=ANOTHER_DEVICE, text="5000")
    assert len(seen) == 4
    for event in seen:
        flat = json.dumps(event.payload)
        for forbidden in (DEVICE, ANOTHER_DEVICE, CONVERSATION, OTHER_CONVERSATION):
            assert forbidden not in flat


def test_search_event_once_per_search(seen, world_used):
    seed(at_area())
    ranked = turn(text="5000")
    assert len(named(seen, "dalila_conversation.search_completed")) == 1
    # choosing a lot at the ranked step is a turn, not a new search
    turn(conversation_id=ranked.conversation_id, choice=f"lot:{ranked.ranked[0].lot_id}")
    assert len(named(seen, "dalila_conversation.search_completed")) == 1
    assert len(named(seen, "dalila_conversation.turn_completed")) == 2
    # a new search after a restart is counted
    turn(conversation_id=ranked.conversation_id, choice="flow:restart")
    seed(at_area())
    turn(conversation_id=ranked.conversation_id, text="6000")
    assert len(named(seen, "dalila_conversation.search_completed")) == 2


def test_unmet_published_for_none_found_and_fewer_than_three_only(seen, world_used):
    seed(at_area(1, 10), "1" * 32)
    full = turn(conversation_id="1" * 32, text="5000")                     # 4 candidates: ranked
    seed(at_area(2, 10), "2" * 32)
    thin = turn(conversation_id="2" * 32, text="5000")                     # 2 candidates
    seed(at_area(4, 20), "3" * 32)
    empty = turn(conversation_id="3" * 32, text="5000")                    # no lot at all
    assert (full.outcome, thin.outcome, empty.outcome) == ("ranked", "fewer_than_three", "none_found")
    searches = named(seen, "dalila_conversation.search_completed")
    unmet = named(seen, "dalila_conversation.search_unmet")
    assert [e.payload["outcome"] for e in searches] == ["ranked", "fewer_than_three", "none_found"]
    assert [e.payload["outcome"] for e in unmet] == ["fewer_than_three", "none_found"]
    assert [e.payload["candidates"] for e in unmet] == [2, 0]
    assert all(set(e.payload) == SEARCH_KEYS for e in unmet)


def test_resume_publishes_nothing(seen, world_used):
    seed(DialogueState(step="ranked", governorate_id=10, zone_code=1, requested_area=5000,
                       shown_lot_ids=(1001, 1002, 1003)))
    service.resume(ResumeRequest(device_id=DEVICE, conversation_id=CONVERSATION))
    assert seen == []


def test_forget_publishes_nothing(seen, world_used):
    from modules.dalila_conversation import contract
    seed(at_area())
    contract.forget(DEVICE, CONVERSATION)
    assert seen == []


def test_same_conversation_same_session_ref(seen, world_used):
    first = turn(choice="governorate:10")
    turn(conversation_id=first.conversation_id, choice="zone:1")
    turn(conversation_id=first.conversation_id, text="5000")
    other = service.converse(ConverseRequest(device_id=ANOTHER_DEVICE, choice="governorate:10"))
    refs = [e.payload["session_ref"] for e in seen]
    assert len(set(refs[:-1])) == 1 and refs[0] == fake_ref(first.conversation_id).ref
    assert refs[-1] == fake_ref(other.conversation_id).ref != refs[0]
    assert {e.payload["session_key_fp"] for e in seen} == {FP}
    assert {e.payload["actor_kind"] for e in seen} == {"user"}


def test_missing_key_publishes_without_ref_and_turn_succeeds(monkeypatch, seen, world_used, caplog):
    def no_key(conversation_id: str):
        raise SessionRefKeyMissing("no key")

    monkeypatch.setattr(identity, "visitor_session_ref", no_key)
    with caplog.at_level("WARNING", logger="dalila_conversation"):
        reply = turn(choice="governorate:10")
    assert reply.step == "zone"
    (event,) = seen
    assert event.payload["session_ref"] is None and event.payload["session_key_fp"] is None
    assert any("without a session reference" in r.getMessage() for r in caplog.records)
    assert CONVERSATION not in caplog.text


def test_publish_failure_does_not_break_turn(monkeypatch, world_used, caplog):
    class Broken:
        def publish(self, event):
            raise RuntimeError(f"boom {SENTINEL}")

    monkeypatch.setattr(insight_events, "bus", Broken())
    seed(at_area())
    with caplog.at_level("WARNING", logger="dalila_conversation"):
        reply = turn(text="5000")
    assert reply.step == "ranked" and reply.outcome == "ranked"
    assert memory.begin(DEVICE, CONVERSATION)[0].step == "ranked"        # the state was saved before publishing
    assert "RuntimeError" in caplog.text and SENTINEL not in caplog.text


def test_fallback_turn_publishes_outcome_fallback(monkeypatch, seen):
    def down(**_):
        raise RuntimeError("tool down")

    with using(world()):
        monkeypatch.setattr(service.tools, "rank_lots", down)
        seed(at_area())
        reply = turn(text="5000")
    assert reply.outcome == "fallback"
    (event,) = named(seen, "dalila_conversation.turn_completed")
    assert event.payload["outcome"] == "fallback" and event.payload["step"] == "ranked"
    # the search itself is counted only for the outcomes the plan names; a fallback is not one of them
    assert named(seen, "dalila_conversation.search_completed") == []


def test_restate_turn_is_published_as_restate(seen, world_used):
    reply = turn(text=SENTINEL)
    assert reply.outcome == "restate"
    (event,) = seen
    assert event.payload["outcome"] == "restate" and event.payload["step"] == "governorate"


def test_search_unmet_not_published_when_the_turn_does_not_search(seen, world_used):
    turn(choice="governorate:10")
    assert named(seen, "dalila_conversation.search_unmet") == []
