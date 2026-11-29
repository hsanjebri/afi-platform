"""Typed text at the governorate and zone steps: exact match to a button label, then to a published synonym."""
import pytest

from modules.dalila_conversation import memory, service
from modules.dalila_conversation.contract import ConverseRequest, DialogueState
from modules.dalila_conversation.tests.conversation_helpers import (
    DEVICE, FakeReads, lot, stub_agent, using, world, zone,
)
from modules.dalila_learning.contract import ConceptRef

CID = "a" * 32
GOVERNORATE = DialogueState(step="governorate", language="fr", script="latin")
ZONE = DialogueState(step="zone", governorate_id=10, language="fr", script="latin")


@pytest.fixture(autouse=True)
def fresh_memory(monkeypatch):
    memory.reset()
    monkeypatch.setattr(service.learning, "published_synonyms", lambda: {})
    yield
    memory.reset()


def ask(text: str, state: DialogueState, fake: FakeReads | None = None):
    memory.save(DEVICE, CID, state)
    with using(fake or world()):
        reply = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=CID, text=text))
    return reply, memory.begin(DEVICE, CID)[0]


@pytest.mark.parametrize("text", ["Kairouan", "KAIROUAN", "  kaïrouan ", "Kairouän", "القيروان"])
def test_governorate_label_moves_to_zone(text):
    reply, state = ask(text, GOVERNORATE)
    assert (reply.step, reply.outcome) == ("zone", "question")
    assert (state.step, state.governorate_id) == ("zone", 10)
    assert (state.pending_term, state.pending_step) == (None, None)


def test_zone_label_moves_to_area():
    reply, state = ask("zone du PORT", ZONE)
    assert reply.step == "area"
    assert (state.step, state.zone_code) == ("area", 1)


def test_arabic_zone_label_moves_to_area():
    _, state = ask("منطقة 2", ZONE)
    assert (state.step, state.zone_code) == ("area", 2)


def test_word_equal_to_two_offered_zones_restates():
    fake = FakeReads([lot(1, 1), lot(2, 2)], [zone(1, 10, name_fr="Medina"), zone(2, 10, name_fr="MÉDINA")])
    reply, state = ask("medina", ZONE, fake)
    assert (reply.outcome, reply.step) == ("restate", "zone")
    assert state.step == "zone" and state.zone_code is None


@pytest.mark.parametrize("text", ["Toutes les zones", "كل المناطق", "Recommencer", "البدء من جديد"])
def test_any_zone_and_restart_are_not_matched_by_typing(text):
    reply, state = ask(text, ZONE)
    assert (reply.outcome, reply.step) == ("restate", "zone")
    assert state.step == "zone"


def test_a_label_of_another_step_is_not_an_exact_match_but_a_free_sentence_reads_it():
    # #297: no exact button matches at this step, so the sentence is read as free text and names the zone
    reply, state = ask("je cherche un terrain dans Zone du port", GOVERNORATE)
    assert (reply.outcome, reply.step, state.zone_code) == ("question", "area", 1)


def test_published_synonym_of_an_offered_governorate_moves_to_zone(monkeypatch):
    monkeypatch.setattr(service.learning, "published_synonyms",
                        lambda: {"el kairouan": ConceptRef(kind="governorate", code=10)})
    reply, state = ask("El-Kairouan", GOVERNORATE)
    assert (reply.step, state.governorate_id) == ("zone", 10)


def test_synonym_of_a_governorate_not_offered_is_ignored(monkeypatch):
    # the synonym points at governorate 99, which is not offered: it moves nothing; the free sentence still names
    # the offered governorate by its recorded name (#297), so the visitor lands on its zone question
    monkeypatch.setattr(service.learning, "published_synonyms",
                        lambda: {"el kairouan": ConceptRef(kind="governorate", code=99)})
    reply, state = ask("El Kairouan", GOVERNORATE)
    assert (reply.outcome, reply.step, state.governorate_id) == ("question", "zone", 10)


def test_synonym_of_a_zone_moves_to_area(monkeypatch):
    monkeypatch.setattr(service.learning, "published_synonyms", lambda: {"le port": ConceptRef(kind="zone", code=1)})
    reply, state = ask("le port", ZONE)
    assert (reply.step, state.zone_code) == ("area", 1)


def test_a_label_wins_over_a_synonym(monkeypatch):
    monkeypatch.setattr(service.learning, "published_synonyms",
                        lambda: {"kairouan": ConceptRef(kind="governorate", code=20)})
    _, state = ask("Kairouan", GOVERNORATE)
    assert state.governorate_id == 10


def test_typed_match_calls_no_model(monkeypatch):
    calls = stub_agent(monkeypatch)
    monkeypatch.setattr(service.learning, "published_synonyms", lambda: {"x y": ConceptRef(kind="zone", code=1)})
    ask("Kairouan", GOVERNORATE)
    ask("x y", ZONE)
    assert calls["count"] == 0
    import modules.dalila_conversation.match as matcher
    source = open(matcher.__file__, encoding="utf-8").read()
    assert "inference" not in source and "agent" not in source


def test_learning_store_raising_gives_a_restate_not_an_exception(monkeypatch):
    def broken():
        raise RuntimeError("store down")

    monkeypatch.setattr(service.learning, "published_synonyms", broken)
    reply, state = ask("mot inconnu", GOVERNORATE)
    assert (reply.outcome, reply.step) == ("restate", "governorate")
    # a label still matches when the synonym lookup is down
    reply, state = ask("Kairouan", GOVERNORATE)
    assert reply.step == "zone"
