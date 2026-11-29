"""The reply shows the area of the state being saved, at every step, on resume and after a failure reset."""
import pytest

from modules.dalila_conversation import memory, service, spoken
from modules.dalila_conversation.contract import ConverseRequest, DialogueState, ResumeRequest, SpokenRequest
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using
from modules.dalila_conversation.tests.test_free_text import invented, invented_world  # noqa: F401 (autouse fixture)
from modules.voice import contract as voice

CID = "d" * 32


def turn(state: DialogueState | None = None, **request):
    if state is not None:
        memory.save(DEVICE, CID, state)
    with using(invented_world()):
        reply = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=CID, language="fr", **request))
    return reply, memory.begin(DEVICE, CID)[0]


def test_arabizi_area_is_shown():
    at_area = DialogueState(step="area", governorate_id=31, zone_code=301, language="fr", script="latin")
    reply, state = turn(at_area, text="n7eb 5000 m2")
    assert (reply.step, reply.requested_area, state.requested_area) == ("ranked", 5000, 5000)


def test_reply_area_equals_saved_state_at_every_step(monkeypatch):
    stub_agent(monkeypatch)
    reply, state = turn(DialogueState(step="governorate", language="fr", script="latin"), text="5000 m2")
    steps = [(reply, state)]
    steps.append(turn(choice="governorate:31"))
    steps.append(turn(choice="zone:301"))
    steps.append(turn(choice=f"lot:{steps[-1][0].ranked[0].lot_id}"))
    steps.append(turn(choice="flow:restart"))
    assert [reply.step for reply, _ in steps] == ["governorate", "zone", "ranked", "done", "governorate"]
    assert [reply.requested_area for reply, _ in steps] == [5000, 5000, 5000, 5000, None]
    for reply, state in steps:
        assert reply.requested_area == state.requested_area


def test_resume_shows_area():
    ranked = DialogueState(step="ranked", governorate_id=31, zone_code=301, requested_area=5000,
                           shown_lot_ids=(3101,), shown_lot_numbers=("A1",), language="fr", script="latin")
    zone_step = DialogueState(step="zone", governorate_id=31, requested_area=4000, language="fr", script="latin")
    for state, want in ((ranked, 5000), (zone_step, 4000)):
        memory.save(DEVICE, CID, state)
        with using(invented_world()):
            reply = service.resume(ResumeRequest(device_id=DEVICE, conversation_id=CID))
        assert reply.requested_area == want == memory.begin(DEVICE, CID)[0].requested_area


def test_failure_reset_shows_no_area(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(service, "_turn", broken)
    start = DialogueState(step="zone", governorate_id=31, requested_area=5000, language="fr", script="latin")
    reply, state = turn(start, text="Kasbaline")
    assert reply.outcome == "fallback"
    assert (reply.requested_area, state.requested_area, state.step) == (None, None, "governorate")


def test_spoken_reply_carries_area(monkeypatch):
    stub_agent(monkeypatch)
    monkeypatch.setattr(voice, "synthesize", lambda *args, **kwargs: None)
    memory.save(DEVICE, CID, DialogueState(step="area", governorate_id=31, zone_code=301, language="fr",
                                           script="latin"))
    with using(invented_world()):
        result = spoken.converse_spoken(
            SpokenRequest(device_id=DEVICE, conversation_id=CID, transcript="5000", language="fr"),
            converse=service.converse, resume=service.resume)
    assert (result.reply.step, result.reply.requested_area) == ("ranked", 5000)
