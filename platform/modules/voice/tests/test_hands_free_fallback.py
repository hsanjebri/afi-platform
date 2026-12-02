"""#91: every audio failure switches to text: `fallback_text`, the microphone no longer read, the port closed."""
import json

import pytest

from modules.inference import contract as inference
from modules.voice.room import TOPIC_REPLY, TOPIC_STATUS, State
from modules.voice.tests.fake_room import FRAME
from modules.voice.tests.fakes import REPLY_TEXT, FixedResponder, patch_detect, patch_inference
from modules.voice.tests.hands_free_helpers import FakeHandsFreeRoom, async_test, started, until


def final_status(room) -> dict:
    topic, payload = room.delivered[-1]
    assert topic == TOPIC_STATUS
    return json.loads(payload)


def assert_fell_back(rig, reason: str) -> None:
    room = rig.room
    assert (rig.sink.state, rig.sink.end_reason, rig.sink.fallback_reason) == (State.ENDED, "fallback", reason)
    final = final_status(room)
    assert (final["state"], final["notice"], final["reason"]) == ("fallback_text", "fallback_text", reason)
    assert final["text"] and room.closed and room.listening_stopped >= 1


@async_test
async def test_no_local_engine_falls_back_to_text(monkeypatch):
    patch_detect(monkeypatch)
    patch_inference(monkeypatch, transcribe_error=inference.NoModelAvailable("no local engine"))
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder(level="internal"))
    await rig.consent()
    rig.speak()
    await rig.task
    assert_fell_back(rig, "stt_unavailable")
    assert room.messages(TOPIC_REPLY)[0]["notice"] == "stt_unavailable"  # the plain notice came first


@async_test
async def test_a_blocked_engine_falls_back_to_text(monkeypatch):
    patch_detect(monkeypatch)
    patch_inference(monkeypatch, enforce_clearance="internal")  # an external engine refuses confidential audio
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder(level="internal"))
    await rig.consent()
    rig.speak()
    await rig.task
    assert_fell_back(rig, "voice_not_allowed")


@async_test
async def test_a_speech_failure_falls_back_after_the_text_reply(monkeypatch):
    patch_detect(monkeypatch)
    patch_inference(monkeypatch, speak_error=RuntimeError("tts down"))
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder(level="internal"))
    await rig.consent()
    rig.speak()
    await rig.task
    assert_fell_back(rig, "speech_unavailable")
    reply = room.messages(TOPIC_REPLY)[0]
    assert (reply["text"], reply["spoken"]) == (REPLY_TEXT, False)  # the answer was still shown


@async_test
async def test_a_failing_audio_publish_falls_back(monkeypatch):
    patch_detect(monkeypatch)
    patch_inference(monkeypatch)
    room = FakeHandsFreeRoom()
    room.script(FRAME, RuntimeError("network"))
    rig = await started(room, FixedResponder(level="internal"))
    await rig.consent()
    rig.speak()
    await rig.task
    assert_fell_back(rig, "publish_failed")


@async_test
async def test_a_lost_network_stops_the_microphone(monkeypatch):
    patch_detect(monkeypatch)
    patch_inference(monkeypatch)
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder())
    await rig.consent()
    room.transport_disconnects()
    await rig.task
    assert (rig.sink.state, rig.sink.end_reason) == (State.ENDED, "participant_left")
    assert room.listening_stopped >= 1 and room.closed


@async_test
async def test_an_unexpected_error_in_the_loop_falls_back(monkeypatch):
    patch_detect(monkeypatch)
    patch_inference(monkeypatch)
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder())
    await rig.consent()

    def boom(pcm):
        raise RuntimeError("segmenter broke")

    monkeypatch.setattr(rig.sink._segmenter, "push", boom)
    rig.speak()
    await rig.task
    assert_fell_back(rig, "fatal")


@async_test
async def test_other_turn_problems_do_not_end_the_session(monkeypatch):
    """Nothing heard, or an answer that is only shown, is not an audio failure: the session keeps listening."""
    patch_detect(monkeypatch)
    patch_inference(monkeypatch, text="   ")
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder())
    await rig.consent()
    rig.speak()
    await rig.turn_done()
    await until(lambda: rig.states()[-1:] == ["listening"])
    assert rig.sink.state is State.OPEN and not room.closed and room.listening_stopped == 0
    rig.room.transport_disconnects()
    await rig.task
