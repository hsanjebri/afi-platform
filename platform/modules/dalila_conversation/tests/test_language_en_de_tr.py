"""English, German and Turkish: the screen locale is accepted, kept, and wins over the typed text."""
import re
from types import SimpleNamespace

import pytest

from modules.dalila_conversation import memory, service
from modules.dalila_conversation.contract import ConverseRequest, DialogueState
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, world
from modules.dalila_conversation.texts import TEXTS

LATIN_ONLY = ["en", "de", "tr"]


@pytest.fixture(autouse=True)
def fresh_memory():
    memory.reset()
    yield
    memory.reset()


def ask(state: DialogueState, conversation_id: str = "a" * 32, **request):
    memory.save(DEVICE, conversation_id, state)
    with using(world()):
        return service.converse(ConverseRequest(device_id=DEVICE, conversation_id=conversation_id, **request))


@pytest.mark.parametrize("language", LATIN_ONLY)
def test_a_screen_locale_is_accepted_and_stored(monkeypatch, language):
    reply = ask(DialogueState(), choice="governorate:10", language=language)
    stored = memory.begin(DEVICE, "a" * 32)[0]
    assert (reply.language, stored.language, stored.script) == (language, language, "latin")
    assert reply.text == TEXTS["question_zone"][language]
    assert all(option.labels[language] for option in reply.choices)


@pytest.mark.parametrize("language", LATIN_ONLY)
def test_the_arabic_rewrite_is_never_called(monkeypatch, language):
    stub_agent(monkeypatch)
    calls = []
    monkeypatch.setattr(service.language, "rewrite_reply", lambda *a, **k: calls.append(a))
    state = DialogueState(step="area", governorate_id=10, zone_code=1, language="fr", script="latin")
    reply = ask(state, text="5000", language=language)
    assert reply.step == "ranked" and calls == []


@pytest.mark.parametrize("language", LATIN_ONLY)
def test_the_locale_beats_a_french_typed_text(monkeypatch, language):
    stub_agent(monkeypatch)
    state = DialogueState(step="area", governorate_id=10, zone_code=1, language=language, script="latin")
    reply = ask(state, text="je veux cinq mille mètres carrés dans cette zone", language=language)
    assert reply.language == language
    assert memory.begin(DEVICE, "a" * 32)[0].language == language


@pytest.mark.parametrize(("typed", "expected"), [
    ("I need an industrial plot of about five thousand square metres near the port", "en"),
    ("Ich suche ein Grundstück in der Nähe des Hafens und brauche viel Platz", "de"),
    ("Limana yakın bir sanayi parseli arıyorum ve geniş bir alana ihtiyacım var", "tr"),
])
def test_a_typed_text_without_locale_sets_the_detected_language(typed, expected):
    reply = ask(DialogueState(), text=typed)
    assert reply.language == expected


def test_an_unknown_latin_text_stays_french():
    reply = ask(DialogueState(), text="xqzv wkrt")
    assert reply.language == "fr"


def test_the_arabic_screen_still_rewrites_in_arabic_script(monkeypatch):
    stub_agent(monkeypatch)
    calls = []

    def rewrite(text, lang, script, **kwargs):   # no model offline: the rewrite itself is stubbed, its call is checked
        calls.append((lang, script))
        return SimpleNamespace(text="هذه أقرب المقاسم إلى طلبك.")

    monkeypatch.setattr(service.language, "rewrite_reply", rewrite)
    state = DialogueState(step="area", governorate_id=10, zone_code=1)
    reply = ask(state, text="5000", language="ar")
    assert reply.language == "ar" and calls == [("ar", "Arab")]
    assert re.search(r"[؀-ۿ]", reply.text)
