"""#91: the boundaries of listening: 700 ms of silence ends an utterance, 30 s cuts it."""
import pytest

from modules.voice import contract as voice
from modules.voice.tests.audio_gen import silence, tone
from modules.voice.tests.fakes import FixedResponder, patch_detect, patch_inference
from modules.voice.tests.hands_free_helpers import DG, FakeHandsFreeRoom, async_test, started, stop, until


@pytest.fixture(autouse=True)
def log(monkeypatch):
    patch_detect(monkeypatch)
    return patch_inference(monkeypatch)


@async_test
@pytest.mark.parametrize("silence_ms,ends", [(699, False), (700, True), (701, True)])
async def test_silence_boundary(log, silence_ms, ends):
    rig = await started(FakeHandsFreeRoom(), FixedResponder(level="internal"))
    await rig.consent()
    rig.feed(DG, tone(600) + silence(silence_ms))
    if ends:
        await until(lambda: len(log.transcribe_requests) == 1)
        await rig.turn_done()
    else:
        assert log.transcribe_requests == [] and rig.sink.state.name == "OPEN"
    await stop(rig)


@async_test
@pytest.mark.parametrize("speech_ms,cut", [(29_900, False), (30_000, True), (30_100, True)])
async def test_maximum_utterance_boundary(log, speech_ms, cut):
    rig = await started(FakeHandsFreeRoom(), FixedResponder(level="internal"))
    await rig.consent()
    rig.feed(DG, tone(speech_ms))  # continuous speech, never a pause
    if cut:
        await until(lambda: len(log.transcribe_requests) >= 1)
        await rig.turn_done()
        # the cut utterance is exactly 30 s: it is transcribed, not refused as too long
        assert not any(m.get("outcome") == "too_long" for m in rig.statuses())
    else:
        assert log.transcribe_requests == [] and rig.sink.state.name == "OPEN"
    await stop(rig)


@async_test
async def test_the_limits_come_from_the_config_not_the_client(log):
    config = voice.HandsFreeConfig(end_silence_ms=200, max_utterance_s=5)
    rig = await started(FakeHandsFreeRoom(), FixedResponder(level="internal"), config=config)
    assert (rig.sink._settings.end_silence_ms, rig.sink._settings.max_utterance_s) == (200, 5)
    await rig.consent()
    rig.feed(DG, tone(600) + silence(200))
    await until(lambda: len(log.transcribe_requests) == 1)
    await rig.turn_done()
    await stop(rig)


def test_config_defaults_and_bounds():
    config = voice.HandsFreeConfig()
    assert (config.room_prefix, config.max_utterance_s, config.end_silence_ms) == ("rassed-dg-", 30.0, 700)
    with pytest.raises(ValueError):
        voice.HandsFreeConfig(end_silence_ms=0)
    with pytest.raises(ValueError):
        voice.HandsFreeConfig(room_prefix="")
    with pytest.raises(ValueError):
        voice.HandsFreeConfig(level="public")  # type: ignore[call-arg]
