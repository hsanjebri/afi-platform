"""The visitor's language: Arabic text gets an Arabic reply and Arabic labels; Arabizi is read by code."""
import re

import pytest

from modules.dalila_conversation import memory, service
from modules.dalila_conversation.contract import ConverseRequest, DialogueState
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, world
from modules.dalila_conversation.texts import TEXTS

HAS_ARABIC = r"[\u0600-\u06ff]"


@pytest.fixture(autouse=True)
def fresh_memory():
    memory.reset()
    yield
    memory.reset()


def ask(monkeypatch, state: DialogueState, conversation_id: str, **request):
    memory.save(DEVICE, conversation_id, state)
    with using(world()):
        return service.converse(ConverseRequest(device_id=DEVICE, conversation_id=conversation_id, **request))


def test_arabic_text_gets_ar_reply_and_ar_choice_labels(monkeypatch):
    stub_agent(monkeypatch)
    reply = ask(monkeypatch, DialogueState(language="fr", script="latin"), "a" * 32, text="نحب أرض في صفاقس")
    assert reply.step == "zone"
    assert reply.text == TEXTS["question_zone"]["ar"]
    assert reply.choices and all(re.search(HAS_ARABIC, option.labels["ar"]) for option in reply.choices)
    assert memory.begin(DEVICE, "a" * 32)[0].governorate_id == 20
    assert memory.begin(DEVICE, "a" * 32)[0].language == "ar"
    assert memory.begin(DEVICE, "a" * 32)[0].script == "arabic"


def test_arabizi_area_parsed_after_conversion(monkeypatch):
    stub_agent(monkeypatch)
    state = DialogueState(step="area", governorate_id=10, zone_code=1, language="fr", script="latin")
    reply = ask(monkeypatch, state, "b" * 32, text="n7eb 5000 m2")
    assert (reply.step, reply.outcome, reply.candidates) == ("ranked", "ranked", 4)
    stored = memory.begin(DEVICE, "b" * 32)[0]
    assert (stored.requested_area, stored.language, stored.script) == (5000, "ar", "arabic")


def test_a_french_visitor_keeps_french(monkeypatch):
    stub_agent(monkeypatch)
    state = DialogueState(step="area", governorate_id=10, zone_code=1, language="ar", script="arabic")
    reply = ask(monkeypatch, state, "c" * 32, text="il me faut 5000 m2")
    stored = memory.begin(DEVICE, "c" * 32)[0]
    assert stored.language == "fr" and stored.requested_area == 5000
    assert reply.step == "ranked"


def test_a_choice_keeps_the_stored_language(monkeypatch):
    stub_agent(monkeypatch)
    state = DialogueState(language="ar", script="arabic")
    reply = ask(monkeypatch, state, "d" * 32, choice="governorate:10")
    assert reply.text == TEXTS["question_zone"]["ar"]
    assert memory.begin(DEVICE, "d" * 32)[0].language == "ar"


def test_ar_screen_gets_arabic_question_on_a_button_turn(monkeypatch):
    stub_agent(monkeypatch)
    reply = ask(monkeypatch, DialogueState(language="fr", script="latin"), "01" * 16,
                choice="governorate:10", language="ar")
    assert reply.text == TEXTS["question_zone"]["ar"]
    assert reply.text == "في أي منطقة صناعية ؟"


def test_fr_screen_keeps_french_when_arabic_is_typed(monkeypatch):
    stub_agent(monkeypatch)
    reply = ask(monkeypatch, DialogueState(language="ar", script="arabic"), "02" * 16,
                text="نحب أرض في صفاقس", language="fr")
    assert reply.step == "zone"
    assert reply.text == TEXTS["question_zone"]["fr"]
    stored = memory.begin(DEVICE, "02" * 16)[0]
    assert stored.governorate_id == 20
    assert (stored.language, stored.script) == ("fr", "latin")


def test_language_none_keeps_detection(monkeypatch):
    stub_agent(monkeypatch)
    reply = ask(monkeypatch, DialogueState(language="fr", script="latin"), "03" * 16,
                text="نحب أرض في صفاقس", language=None)
    assert reply.step == "zone"
    assert reply.text == TEXTS["question_zone"]["ar"]
    assert memory.begin(DEVICE, "03" * 16)[0].governorate_id == 20
    assert memory.begin(DEVICE, "03" * 16)[0].language == "ar"


def test_request_language_is_stored_for_the_next_turn(monkeypatch):
    stub_agent(monkeypatch)
    conversation_id = "04" * 16
    first = ask(monkeypatch, DialogueState(language="fr", script="latin"), conversation_id,
                choice="governorate:10", language="ar")
    with using(world()):
        # the second turn carries no language: the one stored by the first turn is used
        second = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=conversation_id,
                                                  choice="zone:1"))
    assert first.text == TEXTS["question_zone"]["ar"]
    assert second.text == TEXTS["question_area"]["ar"]
