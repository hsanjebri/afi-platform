"""The sector code on the search events: a catalogue code, `other` or `not_asked`, never typed text."""
from modules.dalila_conversation import service
from modules.dalila_conversation.contract import ConverseRequest, DialogueState
from modules.dalila_conversation.tests.conversation_helpers import with_sectors
from modules.dalila_conversation.tests.test_insight_events import (  # noqa: F401  (fixtures)
    CONVERSATION, SENTINEL, at_area, fresh, named, seed, seen, turn, world_used,
)

TURN_EVENT = "dalila_conversation.turn_completed"
SEARCH_EVENT = "dalila_conversation.search_completed"
UNMET_EVENT = "dalila_conversation.search_unmet"


def test_search_event_carries_the_chosen_sector_code(monkeypatch, seen, world_used):
    with_sectors(monkeypatch, "sector_a", "sector_b")
    seed(at_area().model_copy(update={"sector_code": "sector_b"}))
    turn(text="5000")
    search, = named(seen, SEARCH_EVENT)
    assert search.payload["sector"] == "sector_b"


def test_other_is_published_as_other(monkeypatch, seen, world_used):
    with_sectors(monkeypatch, "sector_a")
    seed(at_area().model_copy(update={"sector_code": "other"}))
    turn(text="5000")
    search, = named(seen, SEARCH_EVENT)
    assert search.payload["sector"] == "other"


def test_sector_is_not_asked_when_vocabulary_empty(seen, world_used):
    seed(at_area())
    turn(text="5000")
    search, = named(seen, SEARCH_EVENT)
    assert search.payload["sector"] == "not_asked"


def test_unmet_copy_carries_the_same_sector(monkeypatch, seen, world_used):
    with_sectors(monkeypatch, "sector_a")
    seed(DialogueState(step="area", governorate_id=20, zone_code=4, sector_code="sector_a"))
    turn(text="5000")
    search, = named(seen, SEARCH_EVENT)
    unmet, = named(seen, UNMET_EVENT)
    assert search.payload["sector"] == unmet.payload["sector"] == "sector_a"


def test_turn_completed_has_no_sector(monkeypatch, seen, world_used):
    with_sectors(monkeypatch, "sector_a")
    seed(at_area().model_copy(update={"sector_code": "sector_a"}))
    turn(text="5000")
    event, = named(seen, TURN_EVENT)
    assert "sector" not in event.payload


def test_typed_text_never_reaches_sector(monkeypatch, seen, world_used):
    with_sectors(monkeypatch, "sector_a")
    seed(DialogueState(step="sector", governorate_id=10, language="fr", script="latin"))
    reply = turn(text=SENTINEL)
    assert reply.outcome == "restate"
    reply = turn(conversation_id=CONVERSATION, choice="sector:sector_a")
    assert reply.step == "zone"
    turn(conversation_id=CONVERSATION, choice="zone:1")
    turn(conversation_id=CONVERSATION, text="5000")
    search, = named(seen, SEARCH_EVENT)
    assert search.payload["sector"] == "sector_a"
    assert all(SENTINEL not in repr(event.payload) for event in seen)
