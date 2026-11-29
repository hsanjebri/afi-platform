"""Follow-ups of the free-text addendum: long lot numbers, unclear area at the zone step, the `found` rule."""
from modules.dalila_conversation import memory, service
from modules.dalila_conversation.contract import ConverseRequest, DialogueState
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, FakeReads, lot, stub_agent, using, zone
from modules.dalila_conversation.tests.test_free_text import (  # noqa: F401 (autouse fixture)
    GOVERNORATE, ZONE_OF_31, invented, invented_world, turn)
from modules.dalila_conversation.texts import TEXTS

CID = "c" * 32
LONG = "N" * 40


def test_long_lot_number_still_ranks(monkeypatch):
    stub_agent(monkeypatch)
    world = FakeReads([lot(3101, 301, lot_number=LONG, area=5000)], [zone(301, 31, name_fr="Zone du Lac")])
    memory.save(DEVICE, CID, DialogueState(step="area", governorate_id=31, zone_code=301, language="fr",
                                           script="latin"))
    with using(world):
        reply = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=CID, text="5000", language="fr"))
    assert reply.step == "ranked"
    assert [view.lot_number for view in reply.ranked] == [LONG]
    assert [tag.label for tag in reply.tags if tag.kind in ("LOT", "PDF")] == [None, None]


def test_unclear_area_without_place_at_zone_step_is_a_miss_and_keeps_stored_area():
    # `found` ignores an unclear area alone (spec): miss path, the zone question again, state untouched.
    start = ZONE_OF_31.model_copy(update={"requested_area": 5000})
    reply, state = turn(start, text="6000 m2 ou 7000 m2")
    assert (reply.step, reply.outcome) == ("zone", "restate")
    assert (reply.requested_area, state.requested_area) == (5000, 5000)


def test_hectares_alone_at_governorate_step_is_a_miss(monkeypatch):
    monkeypatch.setattr(service.learning, "capture_term", lambda raw: "captured")
    reply, state = turn(GOVERNORATE, text="5 hectares")
    assert (reply.outcome, reply.step, reply.text) == ("restate", "governorate", TEXTS["question_governorate"]["fr"])
    assert reply.choices
    assert (state.pending_term, state.pending_step, state.requested_area) == ("captured", "governorate", None)


def test_ambiguous_text_in_every_locale():
    for language in ("ar", "en", "de", "tr"):
        assert TEXTS["ambiguous"][language].strip()
    assert any("؀" <= char <= "ۿ" for char in TEXTS["ambiguous"]["ar"])
    assert not any("؀" <= char <= "ۿ" for char in TEXTS["ambiguous"]["en"])
