"""#91: a hands-free session from connection to the end: listen, answer aloud, finish."""
import pytest

from modules.voice import contract as voice
from modules.voice.hands_free import hands_free_settings
from modules.voice.room import TOPIC_REPLY, TOPIC_TRANSCRIPT, State
from modules.voice.tests.fake_room import FRAME
from modules.voice.tests.fakes import REPLY_TEXT, TRANSCRIPT_TEXT, FixedResponder, patch_detect, patch_inference
from modules.voice.tests.hands_free_helpers import DG, FakeHandsFreeRoom, async_test, started, stop, until


@pytest.fixture(autouse=True)
def log(monkeypatch):
    patch_detect(monkeypatch)
    return patch_inference(monkeypatch)


@async_test
async def test_connect_listen_answer_end(log):
    responder = FixedResponder(level="internal")
    room = FakeHandsFreeRoom()
    rig = await started(room, responder)
    await rig.consent()
    rig.speak()
    await rig.turn_done()

    assert room.messages(TOPIC_TRANSCRIPT)[0]["text"] == TRANSCRIPT_TEXT
    reply = room.messages(TOPIC_REPLY)[0]
    assert (reply["text"], reply["spoken"], reply["notice"]) == (REPLY_TEXT, True, None)
    assert FRAME in [label for label, _ in room.delivered]  # the answer was played
    assert rig.states() == ["consent_recorded", "thinking", "listening"]
    assert rig.statuses()[-1]["outcome"] == "spoken"

    await stop(rig)
    assert rig.sink.end_reason == "participant_left"
    assert room.closed and room.listening_stopped >= 1


@async_test
async def test_session_level_is_confidential_and_transcription_is_local(log):
    responder = FixedResponder(level="internal")
    rig = await started(FakeHandsFreeRoom(), responder)
    await rig.consent()
    rig.speak()
    await rig.turn_done()
    (stt,) = log.transcribe_requests
    assert (stt.task, stt.level) == ("voice.transcribe_local", "confidential")
    (tts,) = log.speak_requests
    assert (tts.task, tts.level) == ("voice.speak", "internal")  # only the reply the code cleared reaches speech
    assert responder.calls[0].level == "confidential"
    await stop(rig)


@async_test
async def test_the_environment_cannot_lower_the_level():
    from modules.voice.settings import VoiceSettings
    settings = hands_free_settings(voice.HandsFreeConfig(), "voice.transcribe_local",
                                   VoiceSettings(_env_file=None, data_level="public"))
    assert settings.data_level == "confidential" and settings.stt_task == "voice.transcribe_local"
    assert (settings.max_utterance_s, settings.end_silence_ms) == (30.0, 700)


@async_test
@pytest.mark.parametrize("granted", [None, "confidential"])
async def test_a_reply_without_a_cleared_level_is_shown_not_spoken(log, granted):
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder(level=granted))
    await rig.consent()
    rig.speak()
    await rig.turn_done()
    reply = room.messages(TOPIC_REPLY)[0]
    assert (reply["text"], reply["spoken"], reply["notice"]) == (REPLY_TEXT, False, "not_spoken")
    assert log.speak_requests == []  # nothing went to the speech engine
    assert FRAME not in [label for label, _ in room.delivered]
    assert rig.sink.state is State.OPEN  # no fallback: the session keeps listening
    await stop(rig)


@async_test
async def test_a_second_turn_after_the_first(log):
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder(level="internal"))
    await rig.consent()
    for expected in (1, 2):
        rig.speak()
        await rig.turn_done()
        await until(lambda: len(room.messages(TOPIC_REPLY)) == expected)
    assert rig.states().count("thinking") == 2
    await stop(rig)


@async_test
async def test_participant_left_ends_the_session(log):
    room = FakeHandsFreeRoom()
    rig = await started(room, FixedResponder())
    await rig.consent()
    room.leave(DG)
    await rig.task
    assert (rig.sink.state, rig.sink.end_reason) == (State.ENDED, "participant_left")
    assert room.closed
