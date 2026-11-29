"""The visitor reads AFI's lot number, never the id, unless the lot has none; the state keeps it across steps."""
import pytest

from modules.dalila_conversation import memory, service
from modules.dalila_conversation.contract import ConverseRequest, DialogueState, ResumeRequest
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, failure_agent, stub_agent, using
from modules.dalila_conversation.tests.test_free_text import invented, invented_world  # noqa: F401 (autouse fixture)

CID = "e" * 32
AT_AREA = DialogueState(step="area", governorate_id=31, zone_code=301, language="fr", script="latin")


def turn(state: DialogueState | None = None, **request):
    if state is not None:
        memory.save(DEVICE, CID, state)
    with using(invented_world()):
        reply = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=CID, language="fr", **request))
    return reply, memory.begin(DEVICE, CID)[0]


def ranked_reply(monkeypatch):
    stub_agent(monkeypatch)
    return turn(AT_AREA, text="5000")


WORLD_NUMBERS = {3101: "A1", 3102: "A2", 3103: "05", 3104: None}


def label_of(view) -> str:
    return f"Lot {view.lot_number or view.lot_id}"


def test_ranked_reply_shows_numbers(monkeypatch):
    reply, state = ranked_reply(monkeypatch)
    assert len(reply.ranked) == 3
    assert all(view.lot_number == WORLD_NUMBERS[view.lot_id] for view in reply.ranked)
    assert any(view.lot_number is None for view in reply.ranked)  # the lot with no number is among the three
    by_key = {option.key: option.labels["fr"] for option in reply.choices if option.key.startswith("lot:")}
    assert by_key == {f"lot:{view.lot_id}": label_of(view) for view in reply.ranked}
    assert any(label == "Lot 3104" for label in by_key.values())  # no number: the id is the fallback
    assert {tag.ref: tag.label for tag in reply.tags if tag.kind == "LOT"} == {
        view.lot_id: view.lot_number for view in reply.ranked}
    assert state.shown_lot_numbers == tuple(view.lot_number for view in reply.ranked)


def test_done_step_keeps_numbers(monkeypatch):
    reply, _ = ranked_reply(monkeypatch)
    first = next(view for view in reply.ranked if view.lot_number is not None)
    done, state = turn(choice=f"lot:{first.lot_id}")
    assert done.step == "done"
    remaining = {option.key: option.labels["fr"] for option in done.choices if option.key.startswith("lot:")}
    assert remaining == {f"lot:{view.lot_id}": label_of(view) for view in reply.ranked if view is not first}
    assert [tag.label for tag in done.tags if tag.kind == "CHOIX"] == [first.lot_number]
    assert state.shown_lot_numbers == tuple(view.lot_number for view in reply.ranked)


def test_resume_keeps_numbers(monkeypatch):
    reply, _ = ranked_reply(monkeypatch)
    with using(invented_world()):
        again = service.resume(ResumeRequest(device_id=DEVICE, conversation_id=CID))
    assert [view.lot_number for view in again.ranked] == [view.lot_number for view in reply.ranked]
    assert [option.labels["fr"] for option in again.choices] == [option.labels["fr"] for option in reply.choices]
    assert memory.begin(DEVICE, CID)[0].shown_lot_numbers == tuple(view.lot_number for view in reply.ranked)


@pytest.mark.parametrize("compliant", [True, False])
def test_reply_text_never_prints_lot_id(monkeypatch, compliant):
    if compliant:
        stub_agent(monkeypatch)
    else:
        failure_agent(monkeypatch)
    reply, _ = turn(AT_AREA, text="5000")
    assert reply.ranked
    for view in reply.ranked:
        assert str(view.lot_id) not in reply.text
