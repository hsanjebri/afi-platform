"""The widget's conversation port answered by the assistant: conversation id round trip, focus seeded once from
the page context, citations, guided shortcuts as follow-ups (lot number, never the database id), spoken turn."""
import re
import time

import pytest

from modules.dalila_assistant import contract, memory, place_names, routing, widget_port
from modules.dalila_assistant.models import (
    AssistantReply, Citation, ItemBlock, ParagraphBlock, SpokenAssistantReply, TableBlock)
from modules.dalila_assistant.routes.base import AssistantState
from modules.dalila_assistant.store import MemoryAssistantStore
from modules.dalila_assistant.tests.assistant_helpers import FakePlaceNames
from modules.dalila_assistant.tests.test_route_places import lot_sheet
from modules.dalila_conversation.contract import ChoiceOption
from modules.dalila_tools.contract import SubjectNotFound
from modules.dalila_widget.contract import (
    ConversationAnswer, ConversationRequest, PageContext, SpokenConversationAnswer, SpokenConversationRequest)

LOT_DB_ID = 4917            # a database id: never shown to a person
LOT_NUMBER = "B7"
HEX32 = re.compile(r"^[0-9a-f]{32}$")


def _reply(conversation_id: str, **fields) -> AssistantReply:
    base = dict(conversation_id=conversation_id, route="zone_facts", outcome="code_answer", text="Réponse.",
                language="fr", script="latin", model_written=False)
    return AssistantReply(**{**base, **fields})


class FakeAssistant:
    """Stands in for contract.ask: reads the state through the real memory like the service does, records it,
    then saves `next_state` (or the state unchanged) and returns `reply_fields`."""

    def __init__(self, **reply_fields):
        self.reply_fields = reply_fields
        self.requests = []
        self.states = []
        self.next_state: AssistantState | None = None

    def __call__(self, request):
        state, cid = memory.begin(request.device_id, request.conversation_id)
        self.requests.append(request)
        self.states.append(state)
        memory.save(request.device_id, cid, self.next_state or state)
        return _reply(cid, **self.reply_fields)


@pytest.fixture
def assistant(monkeypatch):
    store = MemoryAssistantStore()
    monkeypatch.setattr(memory, "store", lambda: store)
    monkeypatch.setattr(place_names, "tools", FakePlaceNames())
    place_names.reset()
    fake = FakeAssistant()
    monkeypatch.setattr(contract, "ask", fake)
    return fake


def ask(question="Quelle est la surface de la zone ?", conversation_id=None, **context) -> ConversationAnswer:
    return widget_port.AssistantWidgetPort().answer(ConversationRequest(
        question=question, context=PageContext(**context), channel="widget", conversation_id=conversation_id))


def test_conversation_id_round_trip(assistant):
    first = ask()
    assert HEX32.match(first.conversation_id)
    second = ask(conversation_id=first.conversation_id)
    assert second.conversation_id == first.conversation_id
    one, two = assistant.requests
    assert one.conversation_id == two.conversation_id == first.conversation_id
    assert one.device_id == two.device_id == widget_port.device_id(first.conversation_id)
    assert one.device_id.startswith("widget_") and one.channel == "widget"
    assert first.answerer == "dalila_assistant-v1" and first.sources == []


def test_unknown_conversation_id_starts_a_new_one(assistant):
    answer = ask(conversation_id="f" * 32, zone_code=3)
    assert answer.conversation_id != "f" * 32 and HEX32.match(answer.conversation_id)
    assert assistant.states[0].focus_zone_code == 3


def test_lot_context_seeds_the_focus_once(assistant):
    first = ask(zone_code=3, lot_id=11, language="ar")
    seeded = assistant.states[0]
    assert seeded.focus_zone_code == 3 and seeded.focus_lot_ids == (11,)
    assert assistant.requests[0].language == "ar"
    assistant.next_state = seeded.model_copy(update={"focus_zone_code": 5, "focus_lot_ids": (12,)})
    ask(conversation_id=first.conversation_id, zone_code=3, lot_id=11)
    ask(conversation_id=first.conversation_id, zone_code=3, lot_id=11)
    resumed = assistant.states[2]
    assert resumed.focus_zone_code == 5 and resumed.focus_lot_ids == (12,)


def test_no_context_seeds_an_empty_focus(assistant):
    ask()
    assert assistant.states[0].focus_zone_code is None and assistant.states[0].focus_lot_ids == ()


def test_citations_mapped(assistant):
    assistant.reply_fields = {"citations": [
        Citation(kind="source_page", title="Guide de l'investisseur", url="https://afi.example/guide",
                 excerpt="<img src=x onerror=alert(1)> Pièces à fournir", fetched_at="2026-01-01", label="internal"),
        Citation(kind="zone_document", title="cahier.pdf", document="cahier.pdf", page=3, excerpt="Article 4",
                 label="contractual")]}
    citations = ask().citations
    assert [c.model_dump() for c in citations] == [
        {"title": "Guide de l'investisseur", "url": "https://afi.example/guide",
         "excerpt": "<img src=x onerror=alert(1)> Pièces à fournir", "label": "internal"},
        {"title": "cahier.pdf", "url": None, "excerpt": "Article 4", "label": "contractual"}]


def _choice(key, value, fr, ar):
    return ChoiceOption(key=key, labels={"fr": fr, "ar": ar, "en": fr, "de": fr, "tr": fr}, value=value)


@pytest.fixture
def sheets(monkeypatch):
    def fake_sheet(*, lot_id):
        if lot_id != LOT_DB_ID:
            raise SubjectNotFound("lot")
        return lot_sheet(LOT_DB_ID, number=LOT_NUMBER)
    monkeypatch.setattr(widget_port.tools, "lot_sheet", fake_sheet)


@pytest.mark.parametrize("language, zone_label, lot_word", [("fr", "Gafsa", "Lot"), ("ar", "قفصة", "القطعة")])
def test_choices_become_follow_ups(assistant, sheets, language, zone_label, lot_word):
    assistant.reply_fields = {"language": language, "choices": [
        _choice("zone:4", 4, "Gafsa", "قفصة"),
        _choice(f"lot:{LOT_DB_ID}", LOT_DB_ID, f"Lot {LOT_DB_ID}", f"القسط {LOT_DB_ID}"),
        _choice("lot:5555", 5555, "Lot 5555", "القسط 5555"),   # unknown lot: no number to show, no follow-up
        _choice("flow:restart", None, "Recommencer", "البدء من جديد")]}
    follow_ups = ask(language=language).follow_ups
    assert [f.label for f in follow_ups][0] == zone_label
    lot = follow_ups[1]
    assert lot.label.startswith(f"{lot_word} {LOT_NUMBER}")
    assert all(f.question == f.label for f in follow_ups)
    assert len(follow_ups) == 3
    shown = " ".join(f"{f.label} {f.question}" for f in follow_ups)
    assert str(LOT_DB_ID) not in shown and "5555" not in shown


def test_masked_lot_number_gives_no_follow_up(assistant, monkeypatch):
    monkeypatch.setattr(widget_port.tools, "lot_sheet",
                        lambda *, lot_id: lot_sheet(LOT_DB_ID, number="123456"))  # six digits: withheld
    assistant.reply_fields = {"choices": [_choice(f"lot:{LOT_DB_ID}", LOT_DB_ID, "Lot 1", "القسط 1")]}
    assert ask().follow_ups == []


def test_text_flattens_the_blocks(assistant):
    assistant.reply_fields = {"text": "Voici la zone.", "blocks": [
        ParagraphBlock(text="Intro"), ItemBlock(text="Eau potable"),
        TableBlock(columns=["Champ", "Valeur"], rows=[["Surface", "120 000 m²"]])]}
    assert ask().text == "Voici la zone.\nIntro\n- Eau potable\nChamp | Valeur\nSurface | 120 000 m²"


@pytest.mark.parametrize("outcome, model_written, provisional", [
    ("unavailable", False, True), ("code_answer", False, False), ("answered", True, False)])
def test_provisional_only_when_unavailable(assistant, outcome, model_written, provisional):
    assistant.reply_fields = {"outcome": outcome, "model_written": model_written}
    assert ask().provisional is provisional


def test_reply_language_outside_the_widget_falls_back_to_the_page(assistant):
    assistant.reply_fields = {"language": "de"}
    assert ask(language="en").language == "en"


def test_long_widget_question_is_cut_to_the_assistant_cap(assistant):
    ask(question="zone " * 150)
    assert len(assistant.requests[0].text) <= 500


def test_spoken_turn(monkeypatch):
    store = MemoryAssistantStore()
    monkeypatch.setattr(memory, "store", lambda: store)
    seen = []

    def fake_spoken(request, *, consent_version):
        seen.append((request, consent_version))
        state, cid = memory.begin(request.device_id, request.conversation_id)
        return SpokenAssistantReply(reply=_reply(cid, text="Bonjour.", citations=[
            Citation(kind="source_page", title="T", excerpt="E", label="internal")]),
            audio_b64="QUJD", audio_mime="audio/mpeg", spoken=True)

    monkeypatch.setattr(contract, "ask_spoken", fake_spoken)
    result = widget_port.AssistantWidgetPort().answer_spoken(SpokenConversationRequest(
        transcript="la zone de Gafsa", context=PageContext(language="fr"), consent_version="v1"))
    assert isinstance(result, SpokenConversationAnswer)
    request, consent = seen[0]
    assert consent == "v1" and request.transcript == "la zone de Gafsa" and request.channel == "widget"
    assert request.device_id == widget_port.device_id(request.conversation_id)
    assert result.answer.conversation_id == request.conversation_id
    assert result.answer.text == "Bonjour." and result.answer.citations[0].title == "T"
    assert (result.audio_b64, result.audio_mime) == ("QUJD", "audio/mpeg")


# --- the page context zone: validated by code, never a slow call ----------------------------------------------------

def _timed(**context):
    started = time.monotonic()
    answer = ask(**context)
    return answer, time.monotonic() - started


def test_a_context_zone_name_is_resolved_by_code(assistant):
    _, elapsed = _timed(zone_name="Zone synthétique A")
    assert assistant.states[0].focus_zone_code == 1 and elapsed < 2
    ask(zone_name="zone C")
    assert assistant.states[1].focus_zone_code == 3


def test_an_unknown_context_zone_name_is_ignored(assistant):
    answer, elapsed = _timed(zone_name="SYNTH-SENTINEL-ZZZ")
    assert assistant.states[0].focus_zone_code is None and elapsed < 2
    assert HEX32.match(answer.conversation_id)


def test_a_governorate_with_several_zones_is_no_context_zone(assistant):
    ask(zone_name="Kasserine")
    assert assistant.states[0].focus_zone_code is None


def test_an_unknown_context_zone_code_is_ignored(assistant):
    _, elapsed = _timed(zone_code=99999)
    assert assistant.states[0].focus_zone_code is None and elapsed < 2


def test_a_failing_zone_lookup_never_fails_the_turn(assistant, monkeypatch):
    def boom(code):
        raise RuntimeError("tools down")
    monkeypatch.setattr(place_names, "zone_by_code", boom)
    answer = ask(zone_code=3)
    assert assistant.states[0].focus_zone_code is None and HEX32.match(answer.conversation_id)


def test_a_slow_ontology_mapping_never_holds_the_turn(monkeypatch):
    monkeypatch.setattr(routing, "MAP_TIMEOUT_S", 0.2)
    monkeypatch.setattr(routing.dalila_semantic, "map_concepts", lambda text, *, variety=None: time.sleep(3))
    started = time.monotonic()
    assert routing.named_zone("Zone synthétique A") is None
    assert time.monotonic() - started < 1.5
