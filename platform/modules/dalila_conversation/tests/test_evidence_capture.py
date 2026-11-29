"""The learning loop's evidence: a typed word the flow did not understand, then a zone button."""
import pytest

from modules.dalila_conversation import memory, service
from modules.dalila_conversation import contract as conversation
from modules.dalila_conversation.contract import ConverseRequest, DialogueState, SpokenRequest
from modules.dalila_conversation.store import MemoryDialogueStore
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, world

CID = "c" * 32
ZONE_STATE = DialogueState(step="zone", governorate_id=20, language="fr", script="latin")
ZONE_3 = "https://afi-platform.invalid/dalila/id/zone/3"


@pytest.fixture
def captured(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr("modules.dalila_learning.contract.capture", lambda **kw: calls.append(kw))
    return calls


@pytest.fixture(autouse=True)
def fresh_memory(monkeypatch):
    memory.reset()
    memory.save(DEVICE, CID, ZONE_STATE)
    stub_agent(monkeypatch)
    yield
    memory.reset()


def ask(*, text: str | None = None, choice: str | None = None, **kw):
    with using(world()):
        return service.converse(ConverseRequest(device_id=DEVICE, conversation_id=CID, text=text, choice=choice),
                                **kw)


def test_a_typed_term_then_a_zone_button_is_captured(captured):
    assert ask(text="lac2").outcome == "restate"
    assert captured == []                          # nothing before the button
    ask(choice="zone:3")
    assert captured == [{"term_raw": "lac2", "concept_iri": ZONE_3, "conversation_id": CID, "typed": True}]


def test_the_dialogue_state_still_holds_no_text(captured):
    ask(text="lac2")
    state = memory.begin(DEVICE, CID)[0]
    assert state == ZONE_STATE and "lac2" not in state.model_dump_json()
    assert all(field.annotation is not str or name in {"step", "language", "script"}
               for name, field in DialogueState.model_fields.items())


def test_a_spoken_turn_never_captures(captured, monkeypatch):
    ask(text="lac2")                                # a typed word is pending
    monkeypatch.setattr("modules.voice.contract.synthesize", lambda *a, **k: None)
    with using(world()):
        reply = conversation.converse_spoken(SpokenRequest(device_id=DEVICE, conversation_id=CID,
                                                           transcript="Zone 3", language="fr"))
    assert reply.matched_choice == "zone:3"
    assert captured == []
    with using(world()):
        spoken_text = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=CID, text="lac3"),
                                       evidence=False)
    assert spoken_text.outcome == "restate" and memory.take_term(DEVICE, CID) == "lac2"   # nothing new was kept


def test_a_governorate_button_captures_nothing(captured):
    memory.save(DEVICE, CID, DialogueState(step="governorate", language="fr", script="latin"))
    ask(text="lac2")
    ask(choice="governorate:20")
    assert captured == []


def test_zone_any_names_no_concept(captured):
    ask(text="lac2")
    ask(choice="zone:any")
    assert captured == []


def test_a_term_is_captured_once(captured):
    ask(text="lac2")
    ask(choice="zone:3")
    memory.save(DEVICE, CID, ZONE_STATE)
    ask(choice="zone:4")                            # no new typed word: the first one was taken
    assert len(captured) == 1


def test_the_pending_term_expires(captured):
    now = [1000.0]
    memory._memory_store = MemoryDialogueStore(clock=lambda: now[0])
    memory.save(DEVICE, CID, ZONE_STATE)
    ask(text="lac2")
    now[0] += 1801                                  # one second past the idle expiry of 1800
    ask(choice="zone:3")
    assert captured == []


def test_a_term_one_second_before_expiry_is_still_captured(captured):
    now = [1000.0]
    memory._memory_store = MemoryDialogueStore(clock=lambda: now[0])
    memory.save(DEVICE, CID, ZONE_STATE)
    ask(text="lac2")
    now[0] += 1799
    memory.save(DEVICE, CID, ZONE_STATE)           # the dialogue state itself is rewritten at each turn
    ask(choice="zone:3")
    assert len(captured) == 1


def test_an_unclean_term_is_never_held(captured):
    ask(text="alice@example.test")
    assert memory.take_term(DEVICE, CID) is None
    ask(choice="zone:3")
    assert captured == []


def test_a_capture_failure_never_breaks_the_turn(monkeypatch):
    def boom(**kw):
        raise RuntimeError("store down")

    monkeypatch.setattr("modules.dalila_learning.contract.capture", boom)
    ask(text="lac2")
    reply = ask(choice="zone:3")
    assert reply.step == "area"


def test_forget_erases_the_pending_term(captured):
    ask(text="lac2")
    memory.forget(DEVICE, CID)
    assert memory.take_term(DEVICE, CID) is None


def test_another_device_cannot_take_the_term(captured):
    ask(text="lac2")
    assert memory.take_term("device-ba9876543210fe", CID) is None
    assert memory.take_term(DEVICE, CID) == "lac2"
