"""A spoken sentence end to end, in process: consent, transcription, the published transcript, a fixed responder and
the spoken reply, over a real inference runtime with the fake speech adapter. Audio is generated in code."""
import asyncio
import json

from modules.inference.adapters.fake import FakeAdapter
from modules.inference.tests.test_speech_service import speech_runtime
from modules.voice import contract as voice
from modules.voice.audio import split_frames
from modules.voice.room import TOPIC_CONSENT, TOPIC_REPLY, TOPIC_TRANSCRIPT, State, run_room
from modules.voice.settings import VoiceSettings
from modules.voice.tests.audio_gen import utterance
from modules.voice.tests.fake_room import FRAME, FakeRoom
from modules.voice.tests.fakes import FixedResponder, RecordingPublisher, clip, make_session

SENTENCE = "Bonjour, je voudrais connaitre l'etat de mon dossier d'appel d'offres"
REPLY = "Votre dossier est en cours de traitement."
SCRIPT = {"stt-name": [f"reply:{SENTENCE}"]}
ALICE = "alice-identity"


class OrderedPublisher(RecordingPublisher):
    """Writes every delivery into a shared list, so the order against the responder is visible."""

    def __init__(self, order: list[str]) -> None:
        super().__init__()
        self.order = order

    def _deliver(self, kind, payload, still_open) -> None:
        super()._deliver(kind, payload, still_open)
        self.order.append(kind)


def test_spoken_sentence_is_transcribed_answered_and_spoken_back(tmp_path):
    order: list[str] = []

    class Responder(FixedResponder):
        def __call__(self, request):
            order.append("responder")
            assert request.text == SENTENCE
            return super().__call__(request)

    publisher = OrderedPublisher(order)
    adapter = FakeAdapter(SCRIPT)
    with speech_runtime(tmp_path, adapter=adapter) as world:
        session, _ = make_session(responder=Responder(REPLY, level="public"), publisher=publisher,
                                  level="internal", responder_timeout_s=5)
        result = voice.handle_utterance(session, clip(600))
        assert [call[0] for call in adapter.calls] == ["transcribe", "speak"]
        assert len(world.guards.records) == 2  # one digest egress record per external send
    assert result.outcome == "spoken"
    assert order == ["transcript", "responder", "reply", "play"]
    assert publisher.of("transcript")[0].text == SENTENCE
    assert publisher.of("reply")[0].text == REPLY
    audio, mime = publisher.of("play")[0]
    assert audio[:4] == b"RIFF" and mime == "audio/wav"


def test_unlabelled_session_reaches_no_engine(tmp_path):
    adapter = FakeAdapter(SCRIPT)
    with speech_runtime(tmp_path, adapter=adapter) as world:
        session, publisher = make_session(level=None, granted=False)
        try:
            result = voice.handle_utterance(session, clip(600))
        except voice.VoiceError:
            result = None
        assert adapter.calls == [] and world.guards.records == []
    assert result is None or result.outcome != "spoken"
    assert publisher.of("play") == []


def _drive_room(tmp_path, *, consent: bool):
    """Run a room against the fake transport; returns (room, transcribe/speak call names, order list)."""
    order: list[str] = []
    adapter = FakeAdapter(SCRIPT)

    async def scenario() -> FakeRoom:
        room = FakeRoom()

        def responder(request):
            order.append("responder:" + ",".join(topic for topic, _ in room.delivered))
            return voice.ResponderReply(text=REPLY, level="public")

        settings = VoiceSettings(_env_file=None, data_level="internal", responder_timeout_s=10)
        task = asyncio.create_task(run_room(room, responder=responder, settings=settings))
        end = asyncio.get_running_loop().time() + 5
        while room.sink is None:
            assert asyncio.get_running_loop().time() < end
            await asyncio.sleep(0.01)
        if consent:
            room.deliver_data(ALICE, TOPIC_CONSENT, {"consent": True, "notice_version": "v1"})
            while room.sink.state is not State.OPEN:  # type: ignore[union-attr]
                assert asyncio.get_running_loop().time() < end
                await asyncio.sleep(0.01)
        for frame in split_frames(utterance(), 16000, 20):
            room.deliver_audio(ALICE, frame, 16000)
        if consent:
            while TOPIC_REPLY not in [t for t, _ in room.delivered] or room.sink.state is not State.OPEN:  # type: ignore[union-attr]
                assert asyncio.get_running_loop().time() < end
                await asyncio.sleep(0.01)
        room.transport_disconnects()
        await asyncio.wait_for(task, 15)
        return room

    with speech_runtime(tmp_path, adapter=adapter):
        room = asyncio.run(scenario())
    return room, [call[0] for call in adapter.calls], order


def test_spoken_sentence_through_the_room_with_consent(tmp_path):
    room, calls, order = _drive_room(tmp_path, consent=True)
    topics = [topic for topic, _ in room.delivered]
    assert calls == ["transcribe", "speak"]
    assert TOPIC_TRANSCRIPT in topics and TOPIC_REPLY in topics
    assert topics.index(TOPIC_TRANSCRIPT) < topics.index(TOPIC_REPLY)
    assert len(order) == 1 and order[0].split(":")[1].split(",")[-1] == TOPIC_TRANSCRIPT  # out before the responder
    assert json.loads(dict(room.delivered)[TOPIC_TRANSCRIPT])["text"] == SENTENCE
    frames = [payload for topic, payload in room.delivered if topic == FRAME]
    assert frames and sum(len(f) for f in frames) > 0  # audio came back


def test_same_audio_without_consent_makes_no_transcription_call(tmp_path):
    room, calls, order = _drive_room(tmp_path, consent=False)
    assert calls == [] and order == []
    assert room.delivered == []
