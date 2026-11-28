"""Done when: a guided conversation ends with three ranked lots and no price, date or id differs from the tool."""
import pytest

from modules.agent import service as agent_service
from modules.agent.tests.fakes import FakeModels, make_usage
from modules.dalila_conversation import memory, service
from modules.dalila_conversation.contract import RANKED_TOP, ConverseReply, ConverseRequest, DialogueState
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, using, world
from modules.dalila_tools import contract as tools
from modules.inference.contract import GenerateResult

INTRO = "Voici les lots les plus proches de votre demande."


@pytest.fixture(autouse=True)
def fresh_memory():
    memory.reset()
    yield
    memory.reset()


def use_model(monkeypatch, text: str = INTRO) -> FakeModels:
    models = FakeModels(generate=[GenerateResult(task="dalila.draft", text=text, usage=make_usage())])
    monkeypatch.setattr(agent_service, "InferenceModels", lambda: models)
    return models


def test_a_guided_conversation_ends_with_three_ranked_lots(monkeypatch):
    use_model(monkeypatch)
    with using(world()):
        first = service.converse(ConverseRequest(device_id=DEVICE, choice="governorate:10"))
        conversation_id = first.conversation_id
        second = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=conversation_id,
                                                  choice="zone:1"))
        third = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=conversation_id, text="5000 m2"))
        expected = tools.rank_lots(zone_code=1, governorate_id=10, requested_area=5000, top=RANKED_TOP)

    assert (first.step, second.step, third.step) == ("zone", "area", "ranked")
    assert (third.outcome, third.candidates, third.model_written) == ("ranked", 4, True)
    assert third.text == INTRO

    # every card value equals the tool output, field by field
    assert len(third.ranked) == len(expected.ranked) == RANKED_TOP
    for view, ranked in zip(third.ranked, expected.ranked, strict=True):
        assert view.rank == ranked.rank
        assert view.lot_id == ranked.lot.lot_id
        assert view.zone_code == ranked.lot.zone_code
        assert view.zone_name_fr == ranked.lot.zone_name_fr
        assert view.area == ranked.lot.area
        assert view.score == ranked.score
        assert view.max_score == ranked.max_score

    # no lot-scoped value is written by the model
    for view in third.ranked:
        assert str(view.lot_id) not in third.text
        assert str(view.area) not in third.text

    kinds = [tag.kind for tag in third.tags]
    assert kinds.count("LOT") == 3 and kinds.count("PDF") == 3 and kinds.count("ZONE") == 1
    assert [tag.ref for tag in third.tags if tag.kind == "ZONE"] == [1]
    assert third.grounding_problems == []

    # the reply holds no price, no date and nothing simulated: the ranking returns none of them
    fields = set(ConverseReply.model_fields) | set(type(third.ranked[0]).model_fields)
    assert not fields & {"price", "unit_price", "private_price", "date", "deadline", "expiry"}
    assert "price" not in third.model_dump_json()
    assert third.simulated is False


def test_a_thin_zone_gives_two_cards_and_the_honest_count(monkeypatch):
    # the model is down: the code replies and still draws the cards
    def run(spec, request):
        from modules.agent.contract import AgentReply
        return AgentReply(text="", outcome="fallback", route=None, facts=[], outputs={})

    monkeypatch.setattr(service.agent, "run", run)
    conversation_id = "b" * 32
    memory.save(DEVICE, conversation_id, DialogueState(step="area", governorate_id=10, zone_code=2,
                                                       language="fr", script="latin"))
    with using(world()):
        reply = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=conversation_id, text="4000"))
        expected = tools.rank_lots(zone_code=2, governorate_id=10, requested_area=4000, top=RANKED_TOP)

    assert (reply.outcome, reply.candidates, len(reply.ranked)) == ("fewer_than_three", 2, 2)
    assert [view.lot_id for view in reply.ranked] == [ranked.lot.lot_id for ranked in expected.ranked]
    assert "2 lots" in reply.text and reply.model_written is False
