"""#91: only the Director General, only in a `rassed-dg-` room, only one of them."""
import asyncio
import json

import pytest

from modules.voice import contract as voice
from modules.voice.room import TOPIC_CONSENT, TOPIC_STATUS, State
from modules.voice.tests.fakes import FixedResponder, patch_detect, patch_inference
from modules.voice.tests.hands_free_helpers import (
    CONSENT, DG, OFFICER, SECOND_DG, FakeHandsFreeRoom, async_test, start, started, stop, until)


@pytest.fixture(autouse=True)
def log(monkeypatch):
    patch_detect(monkeypatch)
    return patch_inference(monkeypatch)


@async_test
async def test_a_non_director_general_is_refused_and_removed(log):
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder())
    room.deliver_data(OFFICER, TOPIC_CONSENT, CONSENT)
    rig.speak(OFFICER)
    assert room.removed == [OFFICER]  # removed once, however many events followed
    assert rig.sink.state is State.AWAITING and rig.sink.admitted is None
    assert rig.sink.discarded_frames > 0 and log.transcribe_requests == []
    assert room.messages(TOPIC_STATUS) == []
    await stop(rig)


@async_test
async def test_the_director_general_is_admitted_after_a_refused_participant():
    room = FakeHandsFreeRoom()
    admitted: list[str] = []
    task = asyncio.ensure_future(voice.run_hands_free_room(
        room, config=voice.HandsFreeConfig(), responder=FixedResponder(), on_admitted=admitted.append))
    await until(lambda: room.sink is not None)
    room.deliver_data(OFFICER, TOPIC_CONSENT, CONSENT)
    room.deliver_data(DG, TOPIC_CONSENT, CONSENT)
    await until(lambda: room.sink.state is State.OPEN)
    assert admitted == [DG] and room.removed == [OFFICER]
    room.leave(DG)
    await task


@async_test
async def test_a_room_outside_the_prefix_is_refused():
    for name in ("dalila-visitor-1", "rassed-dg-", "other-rassed-dg-1", ""):
        room = FakeHandsFreeRoom(name=name)
        task = start(room, FixedResponder()).task
        await task
        assert room.sink is None and room.closed
        final = json.loads(room.delivered[-1][1])
        assert (room.delivered[-1][0], final["state"], final["notice"]) == (TOPIC_STATUS, "refused", "voice_not_allowed")


@async_test
async def test_a_room_with_the_prefix_and_an_id_is_accepted():
    room = FakeHandsFreeRoom(name="rassed-dg-x")
    rig = await started(room, FixedResponder())
    await rig.consent()
    await stop(rig)


@async_test
async def test_a_second_director_general_is_refused(log):
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder(level="internal"))
    await rig.consent()
    rig.speak(SECOND_DG)
    room.deliver_data(SECOND_DG, TOPIC_CONSENT, CONSENT)
    assert room.removed == [SECOND_DG] and rig.sink.admitted == DG
    assert log.transcribe_requests == []  # the second one's audio never reached transcription
    rig.speak(DG)
    await rig.turn_done()
    await until(lambda: len(log.transcribe_requests) == 1)
    await stop(rig)


@async_test
async def test_a_refused_participant_leaving_does_not_end_the_session():
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder())
    await rig.consent()
    room.deliver_data(OFFICER, TOPIC_CONSENT, CONSENT)
    room.leave(OFFICER)
    assert rig.sink.state is State.OPEN
    await stop(rig)


@async_test
async def test_an_unknown_participant_has_no_role_and_is_refused():
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder())
    room.deliver_data("stranger", TOPIC_CONSENT, CONSENT)
    assert room.removed == ["stranger"] and rig.sink.state is State.AWAITING
    await stop(rig)
