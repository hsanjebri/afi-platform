"""A typed sentence at the governorate and zone steps: places and area read by code, only what is missing asked."""
import logging

import pytest

from modules.dalila_conversation import memory, service
from modules.dalila_conversation.contract import ConverseRequest, DialogueState
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, FakeReads, lot, stub_agent, using, zone
from modules.dalila_conversation.texts import TEXTS
from modules.dalila_tools import contract as tools

CID = "c" * 32
GOVERNORATE = DialogueState(step="governorate", language="fr", script="latin")
ZONE_OF_31 = DialogueState(step="zone", governorate_id=31, language="fr", script="latin")


def invented_world() -> FakeReads:
    """Governorate 31 (five zones, one named like it) and 32 (one zone); no AFI data."""
    zones = [
        zone(301, 31, name_fr="Zone du Lac"), zone(302, 31, name_fr="Zone du Lac 2"),
        zone(303, 31, name_fr="Kasbaline"), zone(304, 31, name_fr="Medina"), zone(305, 31, name_fr="MÉDINA"),
        zone(321, 32, name_fr="Zone Ennour"),
    ]
    lots = [
        lot(3101, 301, lot_number="A1", area=4800), lot(3102, 301, lot_number="A2", area=5000),
        lot(3103, 301, lot_number="05", area=5200), lot(3104, 301, lot_number=None, area=5000),
        lot(3201, 302, area=5000), lot(3301, 303, area=5000), lot(3401, 304, area=5000), lot(3501, 305, area=5000),
        lot(3601, 321, lot_number="E1", area=4000), lot(3602, 321, lot_number="E2", area=4100),
        lot(3603, 321, lot_number="E3", area=4200),
    ]
    return FakeReads(lots, zones)


@pytest.fixture(autouse=True)
def invented(monkeypatch):
    memory.reset()
    monkeypatch.setattr(service.learning, "published_synonyms", lambda: {})
    monkeypatch.setattr(service.learning, "record_evidence", lambda *args: True)
    monkeypatch.setattr(tools, "governorate_names", lambda: {
        31: tools.GovernorateName(code=31, name_fr="Kasbaline", name_ar="القصبالين", status="to_confirm"),
        32: tools.GovernorateName(code=32, name_fr="Ain Hamra", name_ar="عين الحمراء", status="to_confirm"),
    })
    yield
    memory.reset()


def turn(state: DialogueState | None = None, *, text: str | None = None, choice: str | None = None,
         language: str | None = "fr", source: str = "typed"):
    if state is not None:
        memory.save(DEVICE, CID, state)
    with using(invented_world()):
        reply = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=CID, text=text, choice=choice,
                                                 language=language), source=source)
    return reply, memory.begin(DEVICE, CID)[0]


def test_full_sentence_ranks_at_once(monkeypatch):
    calls = stub_agent(monkeypatch)
    reply, state = turn(GOVERNORATE, text="Kasbaline zone du lac 5000 m2")
    assert (reply.step, reply.requested_area, calls["count"]) == ("ranked", 5000, 1)
    assert (state.governorate_id, state.zone_code, state.requested_area) == (31, 301, 5000)


def test_arabizi_sentence_fills_governorate_and_area():
    reply, state = turn(GOVERNORATE, text="n7eb 3in 7amra 4000 m2")
    assert (reply.step, state.governorate_id, state.requested_area) == ("zone", 32, 4000)
    assert reply.text == TEXTS["question_zone"]["fr"]


def test_arabic_sentence():
    reply, state = turn(GOVERNORATE, text="نحب أرض في القصبالين 5000 متر مربع", language="ar")
    assert (reply.step, state.governorate_id, state.requested_area) == ("zone", 31, 5000)
    assert reply.text == TEXTS["question_zone"]["ar"]


def test_sentence_without_zone_asks_the_zone():
    reply, state = turn(GOVERNORATE, text="je cherche à Kasbaline")
    assert (reply.step, reply.outcome, state.governorate_id, state.requested_area) == ("zone", "question", 31, None)
    assert reply.text == TEXTS["question_zone"]["fr"]
    assert reply.choices[-1].key == "flow:restart" and "zone:301" in [option.key for option in reply.choices]


def test_cued_area_first_then_buttons_rank(monkeypatch):
    calls = stub_agent(monkeypatch)
    reply, state = turn(GOVERNORATE, text="5000 m2")
    assert (reply.step, reply.text, state.requested_area) == ("governorate", TEXTS["question_governorate"]["fr"], 5000)
    reply, state = turn(choice="governorate:31")
    assert (reply.step, state.requested_area) == ("zone", 5000)
    reply, state = turn(choice="zone:301")
    assert (reply.step, reply.requested_area, calls["count"]) == ("ranked", 5000, 1)


def test_bare_number_at_governorate_restates():
    reply, state = turn(GOVERNORATE, text="5000")
    assert (reply.outcome, reply.step, state.requested_area) == ("restate", "governorate", None)


def test_governorate_and_zone_then_area_asked():
    reply, state = turn(GOVERNORATE, text="Kasbaline zone du lac")
    assert (reply.step, reply.outcome, reply.text) == ("area", "question", TEXTS["question_area"]["fr"])
    assert (state.governorate_id, state.zone_code, state.requested_area) == (31, 301, None)


def test_unclear_area_with_place_asks_area_later():
    reply, state = turn(GOVERNORATE, text="Kasbaline zone du lac 6000 m2 ou 7000 m2")
    assert (reply.step, reply.outcome, reply.text) == ("area", "question", TEXTS["restate_area"]["fr"])
    assert state.requested_area is None


def test_unclear_new_area_never_reuses_stored(monkeypatch):
    calls = stub_agent(monkeypatch)
    start = ZONE_OF_31.model_copy(update={"requested_area": 5000})
    reply, state = turn(start, text="zone du lac 6000 m2 ou 7000 m2")
    assert (reply.step, reply.text) == ("area", TEXTS["restate_area"]["fr"])
    assert (state.requested_area, calls["count"]) == (None, 0)


def test_hectares_never_rank(monkeypatch):
    calls = stub_agent(monkeypatch)
    reply, state = turn(GOVERNORATE, text="5 hectares à Kasbaline zone du lac")
    assert (reply.step, reply.text) == ("area", TEXTS["restate_area"]["fr"])
    assert (state.requested_area, calls["count"]) == (None, 0)


def test_ambiguous_governorate_offers_the_candidates():
    reply, state = turn(GOVERNORATE, text="Kasbaline ou Ain Hamra 5000")
    assert (reply.step, reply.outcome, reply.text) == ("governorate", "restate", TEXTS["ambiguous"]["fr"])
    assert [option.key for option in reply.choices] == ["governorate:31", "governorate:32"]
    assert (state.governorate_id, state.requested_area) == (None, 5000)
    reply, state = turn(choice="governorate:32")
    assert (reply.step, state.governorate_id, state.requested_area) == ("zone", 32, 5000)


def test_ambiguous_zone_keeps_governorate_and_area(monkeypatch):
    calls = stub_agent(monkeypatch)
    reply, state = turn(ZONE_OF_31, text="medina 5000 m2")
    assert (reply.step, reply.outcome) == ("zone", "restate")
    assert [option.key for option in reply.choices] == ["zone:304", "zone:305", "flow:restart"]
    assert (state.governorate_id, state.zone_code, state.requested_area) == (31, None, 5000)
    reply, state = turn(choice="zone:304")
    assert (reply.step, state.zone_code, state.requested_area, calls["count"]) == ("ranked", 304, 5000, 0)


def test_ambiguous_zone_at_governorate_step_keeps_governorate():
    reply, state = turn(GOVERNORATE, text="Kasbaline medina")
    assert (reply.step, state.governorate_id) == ("zone", 31)
    assert [option.key for option in reply.choices] == ["zone:304", "zone:305", "flow:restart"]


def test_zone_step_free_text(monkeypatch):
    calls = stub_agent(monkeypatch)
    state = DialogueState(step="zone", governorate_id=32, language="fr", script="latin")
    reply, saved = turn(state, text="zone ennour 4000 m2")
    assert (reply.step, saved.zone_code, saved.requested_area, calls["count"]) == ("ranked", 321, 4000, 1)


def test_unmatched_text_restates_as_before():
    reply, state = turn(GOVERNORATE, text="bonjour")
    assert (reply.outcome, reply.step, reply.text) == ("restate", "governorate", TEXTS["question_governorate"]["fr"])
    assert reply.choices and (state.pending_term, state.pending_step) == ("bonjour", "governorate")


def test_found_text_clears_pending_term():
    start = GOVERNORATE.model_copy(update={"pending_term": "kairwan", "pending_step": "governorate"})
    _, state = turn(start, text="Kasbaline")
    assert (state.pending_term, state.pending_step, state.governorate_id) == (None, None, 31)


def test_spoken_sentence_holds_no_term():
    _, state = turn(GOVERNORATE, text="5000 m2", source="speech")
    assert (state.requested_area, state.pending_term) == (5000, None)
    _, state = turn(GOVERNORATE, text="bonjour", source="speech")
    assert state.pending_term is None


def test_text_at_ranked_still_restates():
    ranked = DialogueState(step="ranked", governorate_id=31, zone_code=301, requested_area=5000,
                           shown_lot_ids=(3101,), shown_lot_numbers=("A1",), language="fr", script="latin")
    reply, state = turn(ranked, text="Kasbaline zone du lac 5000 m2")
    assert (reply.outcome, reply.step, state.step) == ("restate", "ranked", "ranked")


def test_no_agent_call_before_ranking(monkeypatch):
    calls = stub_agent(monkeypatch)
    turn(GOVERNORATE, text="Kasbaline 5000 m2")
    turn(ZONE_OF_31, text="zone du lac")
    turn(GOVERNORATE, text="Kasbaline ou Ain Hamra")
    turn(GOVERNORATE, text="bonjour")
    assert calls["count"] == 0


def test_typed_sentence_not_in_logs(caplog):
    caplog.set_level(logging.DEBUG)
    turn(GOVERNORATE, text="SENTINEL-WORD-4417 5000 m2 à Kasbaline")
    assert "SENTINEL" not in caplog.text and "4417" not in caplog.text


def test_restart_after_pending_area_clears_it():
    start = ZONE_OF_31.model_copy(update={"requested_area": 5000})
    reply, state = turn(start, choice="flow:restart")
    assert (reply.step, state.step, state.requested_area) == ("governorate", "governorate", None)
