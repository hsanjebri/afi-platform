"""#91: speaking over the answer, or the button, stops the playback and counts as interrupted, at any moment."""
import threading

import pytest

from modules.voice.room import TOPIC_REPLY, State
from modules.voice.tests.audio_gen import tone
from modules.voice.tests.fake_room import FRAME
from modules.voice.tests.fakes import REPLY_TEXT, BlockingResponder, FixedResponder, patch_detect, patch_inference
from modules.voice.tests.hands_free_helpers import (
    DG, OFFICER, FakeHandsFreeRoom, async_test, started, stop, until)


@pytest.fixture(autouse=True)
def log(monkeypatch):
    patch_detect(monkeypatch)
    return patch_inference(monkeypatch)


def frames_delivered(room) -> int:
    return len([label for label, _ in room.delivered if label == FRAME])


@async_test
async def test_the_button_during_the_answer_clears_the_queue(log):
    room = FakeHandsFreeRoom()
    room.script(FRAME, "wait")  # the first audio frame never completes: the answer is being said
    rig = await started(room, FixedResponder(level="internal"))
    await rig.consent()
    rig.speak()
    await until(lambda: FRAME in room.attempts)
    rig.interrupt()
    assert room.cleared == 1 and rig.sink.interruptions == 1 and rig.sink.turn_interrupted
    await rig.turn_done()  # the turn ended as cancelled and the session listens again
    assert frames_delivered(room) == 0  # nothing more was played after the interruption
    assert rig.states() == ["consent_recorded", "thinking", "interrupted", "listening"]
    assert rig.statuses()[-1]["outcome"] == "cancelled"
    await stop(rig)


@async_test
async def test_talking_over_the_answer_interrupts_it(log):
    room = FakeHandsFreeRoom()
    room.script(FRAME, "wait")
    rig = await started(room, FixedResponder(level="internal"))
    await rig.consent()
    rig.speak()
    await until(lambda: FRAME in room.attempts)
    rig.talk_over()
    assert room.cleared == 1
    await until(lambda: "interrupted" in rig.states())
    await rig.turn_done()
    await stop(rig)


@async_test
async def test_a_short_noise_does_not_interrupt(log):
    room = FakeHandsFreeRoom()
    room.script(FRAME, "wait")
    rig = await started(room, FixedResponder(level="internal"))
    await rig.consent()
    rig.speak()
    await until(lambda: FRAME in room.attempts)
    rig.feed(DG, tone(280))  # under min_speech_ms
    assert room.cleared == 0 and rig.sink.interruptions == 0
    room.release(FRAME)
    await rig.turn_done()
    await stop(rig)


@async_test
async def test_interrupting_while_the_answer_is_prepared_drops_it(log):
    release = threading.Event()
    responder = BlockingResponder(release, level="internal")
    room = FakeHandsFreeRoom()
    rig = await started(room, responder)
    await rig.consent()
    rig.speak()
    await until(responder.started.is_set)
    rig.interrupt()
    release.set()
    await rig.turn_done()
    assert room.messages(TOPIC_REPLY) == [] and log.speak_requests == []
    await until(lambda: "interrupted" in rig.states())
    await stop(rig)


@async_test
async def test_interrupting_while_listening_resets_and_stays_open(log):
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder(level="internal"))
    await rig.consent()
    discards = room.discard_calls
    rig.feed(DG, tone(300))
    rig.interrupt()
    assert rig.sink.state is State.OPEN and room.discard_calls == discards + 1 and room.cleared == 1
    await until(lambda: rig.states()[-1:] == ["interrupted"])
    await stop(rig)


@async_test
async def test_a_turn_after_an_interruption_is_spoken_normally(log):
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder(level="internal"))
    await rig.consent()
    rig.interrupt()
    rig.speak()
    await rig.turn_done()
    await until(lambda: len(room.messages(TOPIC_REPLY)) == 1)
    assert room.messages(TOPIC_REPLY)[0]["text"] == REPLY_TEXT and frames_delivered(room) > 0
    await stop(rig)


@async_test
async def test_only_the_admitted_participant_can_interrupt(log):
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder())
    await rig.consent()
    rig.interrupt(OFFICER)
    assert rig.sink.interruptions == 0 and room.cleared == 0
    await stop(rig)


@async_test
async def test_an_interruption_after_the_end_is_ignored(log):
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder())
    await rig.consent()
    room.leave(DG)
    await rig.task
    rig.sink.interrupt()
    assert rig.sink.interruptions == 0
