"""« n7eb 5000 m2 f Kasserine » enters the guided ranking at any step; the surface bounds are read by code (#297)."""
import pytest

from modules.dalila_conversation.tests.conversation_helpers import stub_agent

from modules.dalila_conversation.contract import MAX_REQUESTED_AREA
from modules.dalila_conversation.route_free_text import read_area
from modules.dalila_conversation.tests.free_text_helpers import STEPS, ask


@pytest.fixture(autouse=True)
def _agent(monkeypatch):
    stub_agent(monkeypatch)


@pytest.mark.parametrize("step", list(STEPS))
def test_arabizi_request_ranks_three_lots_from_any_step(step):
    reply, state = ask("n7eb 5000 m2 f Kasserine", state=STEPS[step])
    assert (reply.step, reply.outcome, reply.candidates) == ("ranked", "ranked", 4)
    assert reply.route is None or reply.route == "find_land"
    assert len(reply.ranked) == 3
    assert [view.lot_id for view in reply.ranked] == list(state.shown_lot_ids)   # the map shows these lots
    assert (state.governorate_id, state.requested_area, state.last_route) == (11, 5000, "find_land")
    assert reply.language == "ar"


def test_the_ranking_is_the_tool_ranking_not_a_model_one():
    from modules.dalila_conversation.tests.conversation_helpers import using
    from modules.dalila_tools import contract as tools

    from modules.dalila_conversation.tests.free_text_helpers import free_world

    reply, _ = ask("je cherche 5000 m2 à Kasserine")
    with using(free_world()):
        expected = tools.rank_lots(governorate_id=11, requested_area=5000, top=3)
    assert [(view.lot_id, view.score) for view in reply.ranked] == [(r.lot.lot_id, r.score) for r in expected.ranked]
    assert reply.candidates == expected.candidates


def test_surface_without_a_place_asks_the_governorate():
    reply, state = ask("il me faut 5000 m2")
    assert (reply.step, reply.outcome, reply.ranked) == ("governorate", "question", [])
    assert "gouvernorat" in reply.text.lower()
    assert state.step == "governorate"


def test_a_place_without_a_surface_asks_the_zone_then_the_surface():
    reply, state = ask("je cherche un terrain à Kasserine")
    assert (reply.step, state.governorate_id, state.requested_area) == ("zone", 11, None)
    reply, state = ask("je cherche un terrain dans Zone A", state=state)
    assert (reply.step, state.zone_code) == ("area", 5)


def test_a_known_place_reuses_the_stored_governorate_for_a_new_surface():
    reply, state = ask("plutôt 9000 m2", state=STEPS["done"].model_copy(update={"zone_code": None}))
    # no land cue and no place: a lone surface next to no surface word is still a surface because of the cue
    assert (reply.step, state.requested_area) == ("ranked", 9000)
    assert state.chosen_lot_ids == ()


@pytest.mark.parametrize("text, expected", [
    ("4999 m2", (4999, False)), ("5000 m2", (5000, False)), ("5 000 m2", (5000, False)),
    ("٥٠٠٠ متر مربع", (5000, False)), ("10000000 m2", (MAX_REQUESTED_AREA, False)),
    ("10000001 m2", (None, True)), ("0 m2", (None, True)), ("5000 m2 ou 6000 m2", (None, True)),
    ("bonjour", (None, False)), ("surface 7000", (7000, False)), ("lot 12", (None, False)),
])
def test_surface_bounds_and_forms(text, expected):
    assert read_area(text) == expected


def test_surface_out_of_bounds_restates_the_surface_and_keeps_the_state():
    reply, state = ask("10000001 m2 à Kasserine", state=STEPS["area"])
    assert (reply.outcome, reply.step) == ("restate", "area")
    assert state.requested_area is None


@pytest.mark.parametrize("area, ranked_ids", [(4999, [5001, 5002, 5003]), (5001, [5003, 5002, 5001])])
def test_surface_boundaries_give_the_tool_order(area, ranked_ids):
    reply, _ = ask(f"{area} m2 à Kasserine zone A")
    assert [view.lot_id for view in reply.ranked] == ranked_ids
