"""Choosing lots at the done step: up to three shown lots, never one twice, never one the reply did not show."""
import pytest

from modules.dalila_conversation import choices, memory, service
from modules.dalila_conversation.contract import MAX_CHOSEN_LOTS, RANKED_TOP, ConverseRequest, DialogueState
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, world
from modules.dalila_tools import contract as tools

CONVERSATION = "a" * 32


@pytest.fixture(autouse=True)
def fresh_memory():
    memory.reset()
    yield
    memory.reset()


def shown_lots() -> tuple[int, ...]:
    """The lot ids the ranking of zone 1 shows for 5000 m2, in rank order."""
    with using(world()):
        ranking = tools.rank_lots(zone_code=1, governorate_id=10, requested_area=5000, top=RANKED_TOP)
    return tuple(ranked.lot.lot_id for ranked in ranking.ranked)


def seed(shown: tuple[int, ...]) -> None:
    memory.save(DEVICE, CONVERSATION, DialogueState(
        step="ranked", governorate_id=10, zone_code=1, requested_area=5000, shown_lot_ids=shown,
        language="fr", script="latin"))


def choose(choice: str):
    with using(world()):
        return service.converse(ConverseRequest(device_id=DEVICE, conversation_id=CONVERSATION, choice=choice))


def test_three_lots_chosen_through_the_flow(monkeypatch):
    stub_agent(monkeypatch)
    shown = shown_lots()
    assert shown[:2] == (1002, 1004)
    seed(shown)
    first = choose(f"lot:{shown[0]}")
    second = choose(f"lot:{shown[1]}")
    third = choose(f"lot:{shown[2]}")
    assert (first.step, second.step, third.step) == ("done", "done", "done")
    stored = memory.begin(DEVICE, CONVERSATION)[0]
    assert stored.chosen_lot_ids == shown
    assert [tag.ref for tag in third.tags if tag.kind == "CHOIX"] == list(shown)
    # the cap is reached: no lot button is offered any more, only a fresh start
    assert [option.key for option in third.choices] == ["flow:restart"]


def test_done_offers_only_unchosen_shown_lots():
    state = DialogueState(step="done", shown_lot_ids=(1002, 1004, 1003), chosen_lot_ids=(1002,))
    assert [option.key for option in choices.choices_for(state)] == ["lot:1004", "lot:1003", "flow:restart"]
    at_cap = DialogueState(step="done", shown_lot_ids=(1002, 1004, 1003),
                           chosen_lot_ids=(1002, 1004, 1003))
    assert len(at_cap.chosen_lot_ids) == MAX_CHOSEN_LOTS
    assert [option.key for option in choices.choices_for(at_cap)] == ["flow:restart"]
