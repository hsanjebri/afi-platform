"""Capture of a typed, unmatched term and its click: pending term, evidence, speech never counts."""
import hashlib

import pytest

from modules.dalila_conversation import memory, service
from modules.dalila_conversation.contract import ConverseRequest, DialogueState
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, world
from modules.dalila_learning.contract import ConceptRef

CID = "b" * 32
START = DialogueState(step="governorate", language="fr", script="latin")


@pytest.fixture(autouse=True)
def learning(monkeypatch):
    """A recording stand-in for the evidence call and an empty synonym list; capture_term is the real one."""
    memory.reset()
    seen: list[tuple[str, ConceptRef, str]] = []

    def record(term, concept, reference):
        seen.append((term, concept, reference))
        return True

    monkeypatch.setattr(service.learning, "record_evidence", record)
    monkeypatch.setattr(service.learning, "published_synonyms", lambda: {})
    yield seen
    memory.reset()


def turn(*, text: str | None = None, choice: str | None = None, speech: bool = False):
    with using(world()):
        return service.converse(ConverseRequest(device_id=DEVICE, conversation_id=CID, text=text, choice=choice),
                                source="speech" if speech else "typed")


def stored() -> DialogueState:
    return memory.begin(DEVICE, CID)[0]


@pytest.fixture
def at_start():
    memory.save(DEVICE, CID, START)


def test_unmatched_text_then_click_records_one_pair(at_start, learning):
    assert turn(text="Kairwan").outcome == "restate"
    assert (stored().pending_term, stored().pending_step) == ("kairwan", "governorate")
    assert turn(choice="governorate:10").step == "zone"
    assert len(learning) == 1
    term, concept, reference = learning[0]
    assert (term, concept) == ("kairwan", ConceptRef(kind="governorate", code=10))
    assert reference == hashlib.sha256(CID.encode()).hexdigest()[:32]
    assert len(reference) == 32 and CID not in reference
    assert (stored().pending_term, stored().pending_step) == (None, None)


def test_zone_step_records_a_zone(at_start, learning):
    memory.save(DEVICE, CID, DialogueState(step="zone", governorate_id=10))
    turn(text="el mina")
    turn(choice="zone:2")
    assert [(t, c) for t, c, _ in learning] == [("el mina", ConceptRef(kind="zone", code=2))]


def test_pending_term_is_stored_normalized(at_start):
    turn(text="  KAIRWÀN-Nord ")
    assert stored().pending_term == "kairwan nord"
    raw = memory.store().get(memory.key(DEVICE, CID))
    assert "KAIRW" not in raw and "kairwan nord" in raw


def test_second_miss_replaces_the_pending_term(at_start):
    turn(text="premier")
    turn(text="second")
    assert stored().pending_term == "second"


def test_pending_term_cleared_on_step_change(at_start, learning):
    turn(text="kairwan")
    turn(choice="governorate:10")            # to zone: cleared
    assert stored().pending_term is None
    turn(choice="zone:1")                    # to area: nothing to record
    assert len(learning) == 1


def test_pending_term_cleared_on_restart(learning):
    memory.save(DEVICE, CID, DialogueState(step="zone", governorate_id=10))   # restart is offered from `zone`
    turn(text="kairwan")
    assert stored().pending_step == "zone"
    turn(choice="flow:restart")
    assert (stored().pending_term, stored().pending_step) == (None, None)
    assert learning == []


def test_pending_term_cleared_on_resolution(at_start, learning):
    turn(text="kairwan")
    turn(text="Kairouan")                    # a label: resolved by typing, no evidence
    assert stored().step == "zone"
    assert (stored().pending_term, stored().pending_step) == (None, None)
    assert learning == []


def test_pending_term_cleared_on_speech_turn(at_start, learning):
    turn(text="kairwan")
    turn(text="encore un mot", speech=True)
    assert (stored().pending_term, stored().pending_step) == (None, None)
    turn(choice="governorate:10")
    assert learning == []


def test_click_at_another_step_records_nothing(learning):
    memory.save(DEVICE, CID, DialogueState(step="zone", governorate_id=10, pending_term="kairwan",
                                           pending_step="governorate"))
    turn(choice="zone:1")
    assert learning == []


def test_any_zone_click_records_nothing(learning):
    memory.save(DEVICE, CID, DialogueState(step="zone", governorate_id=10))
    turn(text="partout")
    turn(choice="zone:any")
    assert learning == []
    assert stored().step == "area" and stored().pending_term is None


def test_unmatched_text_then_a_refused_click_keeps_the_term(at_start, learning):
    turn(text="kairwan")
    turn(choice="governorate:99")            # not offered: restate
    assert stored().pending_term == "kairwan"
    turn(choice="governorate:20")
    assert [c.code for _, c, _ in learning] == [20]


@pytest.mark.parametrize("text", ["alice@example.test", '"alice"@example.test', "5dt", "Kairwan 2026", "a"])
def test_text_with_personal_data_leaves_no_pending_term(at_start, text):
    assert turn(text=text).outcome == "restate"
    assert (stored().pending_term, stored().pending_step) == (None, None)
    raw = memory.store().get(memory.key(DEVICE, CID))
    assert "example" not in raw and "alice" not in raw


def test_spoken_turns_never_record_evidence(at_start, learning):
    # spoken unmatched, then a spoken click-like match
    turn(text="kairwan", speech=True)
    assert stored().pending_term is None
    turn(choice="governorate:10", speech=True)
    assert learning == []
    # typed unmatched, then a spoken match of the button
    memory.save(DEVICE, CID, START)
    turn(text="kairwan")
    assert stored().pending_term == "kairwan"
    turn(choice="governorate:10", speech=True)
    assert learning == []
    assert (stored().step, stored().pending_term) == ("zone", None)


def test_spoken_contract_path_never_records_evidence(monkeypatch, learning):
    from modules.dalila_conversation import contract
    from modules.dalila_conversation.contract import SpokenRequest
    from modules.voice import contract as voice

    monkeypatch.setattr(voice, "synthesize", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no voice")))
    memory.save(DEVICE, CID, DialogueState(step="governorate", pending_term="kairwan", pending_step="governorate"))
    with using(world()):
        contract.converse_spoken(SpokenRequest(device_id=DEVICE, conversation_id=CID, transcript="Kairouan"))
    assert learning == []
    assert stored().pending_term is None


def test_learning_down_turn_still_answers(at_start, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("learning down")

    monkeypatch.setattr(service.learning, "capture_term", broken)
    monkeypatch.setattr(service.learning, "published_synonyms", broken)
    assert turn(text="kairwan").outcome == "restate"
    monkeypatch.setattr(service.learning, "record_evidence", broken)
    memory.save(DEVICE, CID, DialogueState(step="governorate", pending_term="kairwan", pending_step="governorate"))
    reply = turn(choice="governorate:10")
    assert (reply.step, reply.outcome) == ("zone", "question")
    assert stored().pending_term is None


def test_nothing_typed_is_logged(at_start, caplog):
    with caplog.at_level("DEBUG"):
        turn(text="motsecretxyz")
        turn(choice="governorate:10")
    assert "motsecretxyz" not in caplog.text
