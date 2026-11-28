"""The three ranked lots, and the honest outcome when fewer exist: 0, 2, 3 and 4 candidates."""
import pytest

from modules.dalila_conversation import memory, service
from modules.dalila_conversation.contract import RANKED_TOP, ConverseRequest, DialogueState
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, world
from modules.dalila_tools import contract as tools

CONTEXT = {"zone_code": 1, "governorate_id": 10, "state_code": None, "nature_code": None, "min_area": None,
           "max_area": None, "requested_area": 5000, "top": RANKED_TOP}


@pytest.fixture(autouse=True)
def fresh_memory():
    memory.reset()
    yield
    memory.reset()


def turn(monkeypatch, *, zone_code: int = 1, governorate_id: int = 10, conversation_id: str = "a" * 32):
    memory.save(DEVICE, conversation_id, DialogueState(step="area", governorate_id=governorate_id,
                                                       zone_code=zone_code, language="fr", script="latin"))
    with using(world()):
        return service.converse(ConverseRequest(device_id=DEVICE, conversation_id=conversation_id, text="5000"))


def test_three_candidates_give_the_three_ranked_lots(monkeypatch):
    stub_agent(monkeypatch)
    reply = turn(monkeypatch, zone_code=3, governorate_id=20)
    assert (reply.outcome, reply.candidates, len(reply.ranked)) == ("ranked", 3, 3)
    assert [view.rank for view in reply.ranked] == [1, 2, 3]


def test_four_candidates_show_three_cards_and_the_true_count(monkeypatch):
    stub_agent(monkeypatch)
    reply = turn(monkeypatch, zone_code=1)
    assert (reply.outcome, reply.candidates, len(reply.ranked)) == ("ranked", 4, 3)


def test_two_candidates_say_two_without_padding(monkeypatch):
    calls = stub_agent(monkeypatch)
    reply = turn(monkeypatch, zone_code=2)
    assert (reply.outcome, reply.candidates, len(reply.ranked)) == ("fewer_than_three", 2, 2)
    assert "2" in reply.text and reply.model_written is False
    assert calls["count"] == 0      # a thin zone never calls the model


def test_two_candidates_bad_intro_keeps_fewer_than_three(monkeypatch):
    calls = stub_agent(monkeypatch, text="Le lot 2001 fait 4000 m2.")
    reply = turn(monkeypatch, zone_code=2)
    assert (reply.outcome, reply.candidates) == ("fewer_than_three", 2)
    assert reply.grounding_problems == []
    assert "2" in reply.text and reply.model_written is False
    assert calls["count"] == 0


def test_zero_candidates_bad_intro_keeps_none_found(monkeypatch):
    calls = stub_agent(monkeypatch, text="Le lot 2001 fait 4000 m2.")
    memory.save(DEVICE, "b" * 32, DialogueState(step="area", governorate_id=20, zone_code=4, language="fr",
                                                script="latin"))
    with using(world()):
        reply = service.converse(ConverseRequest(device_id=DEVICE, conversation_id="b" * 32, text="5000"))
    assert (reply.outcome, reply.candidates) == ("none_found", 0)
    assert reply.grounding_problems == []
    assert calls["count"] == 0


def test_three_candidates_call_the_model_once(monkeypatch):
    calls = stub_agent(monkeypatch)
    reply = turn(monkeypatch, zone_code=3, governorate_id=20)
    assert (reply.outcome, reply.candidates) == ("ranked", 3)
    assert calls["count"] == 1


def test_zero_candidates_widen_the_request(monkeypatch):
    memory.save(DEVICE, "b" * 32, DialogueState(step="area", governorate_id=20, zone_code=4, language="fr",
                                                script="latin"))
    with using(world()):
        reply = service.converse(ConverseRequest(device_id=DEVICE, conversation_id="b" * 32, text="5000"))
    assert (reply.outcome, reply.candidates, reply.ranked) == ("none_found", 0, [])
    assert {option.key for option in reply.choices} == {"zone:3", "flow:restart"}
    assert reply.step == "ranked"


def test_tie_order_follows_tie_break(monkeypatch):
    with using(world()):
        ranking = tools.rank_lots(**CONTEXT)
    stub_agent(monkeypatch)
    reply = turn(monkeypatch, zone_code=1)
    # the cards keep the tool's own order, ties included: 1002 and 1004 score the same, B before D
    assert [view.lot_id for view in reply.ranked] == [ranked.lot.lot_id for ranked in ranking.ranked]
    tied = [ranked.lot.lot_id for ranked in ranking.ranked if ranked.score == ranking.ranked[0].score]
    assert tied == [1002, 1004]
    # the rule the tool states is the one the cards follow (zone code, then lot number)
    assert "lot number" in ranking.tie_break
