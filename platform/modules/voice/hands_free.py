"""voice hands-free room (#91): one Director General, no button, interruption and a fallback to text.

It is the push-to-talk room loop (`room.RoomSession`) with four additions, all in this file:

- admission: only a participant holding the `director_general` role, only in a room named `rassed-dg-*`, and only
  one of them; anyone else is refused and removed, and their audio and data are discarded;
- level: the session runs at `confidential` whatever the environment says, speech to text goes through a local-only
  task, and the reply is spoken only when the responder's code granted it a level (`speech_level_from_reply`);
- interruption: the DG speaking over the answer, or the `afi.voice.interrupt` topic, clears the playback queue and
  cancels what is still being delivered, at any moment;
- fallback: any audio failure sends `fallback_text`, stops listening to the microphone and disconnects. The client
  keeps its text box and its commands.

Client protocol additions (parsed like the others, never carrying a level, a task or an actor):
  in  afi.voice.interrupt   any payload, from the admitted participant
  out afi.voice.status      state "thinking" (an utterance was taken), "interrupted", "fallback_text" (final,
                            with "reason"), "refused" (final, the room or the participant is not admitted)
Nothing is kept and no text is logged; a log line carries counts and class names only.
"""
import asyncio
from collections.abc import Callable
from typing import Any

import numpy as np
from kernel.telemetry import get_logger
from modules.voice import contract as voice
from modules.voice.room import (
    CLOSE_WAIT_S,
    FRAME_MS,
    TOPIC_STATUS,
    RoomPublisher,
    RoomSession,
    State,
    _encode,
    run_session,
)
from modules.voice.settings import VoiceSettings, get_voice_settings

logger = get_logger("voice")

TOPIC_INTERRUPT = "afi.voice.interrupt"
DIRECTOR_GENERAL = "director_general"
LOCAL_STT_TASK = "voice.transcribe_local"
# the turn outcomes that mean the audio path is not working: the session switches to text
FALLBACK_OUTCOMES = frozenset({"stt_unavailable", "voice_not_allowed", "publish_failed"})
CONFIDENTIAL = "confidential"


class _BargeInDetector:
    """Counts consecutive voiced 20 ms frames of the participant while an answer is being prepared or played."""

    def __init__(self, sample_rate: int, energy_threshold: int, min_speech_ms: int) -> None:
        self._frame_bytes = sample_rate * FRAME_MS // 1000 * 2
        self._threshold = energy_threshold
        self._needed = max(1, -(-min_speech_ms // FRAME_MS))
        self._carry = b""
        self._run = 0

    def reset(self) -> None:
        self._carry = b""
        self._run = 0

    def push(self, pcm: bytes) -> bool:
        data = self._carry + pcm
        usable = len(data) - len(data) % self._frame_bytes
        self._carry = data[usable:]
        for start in range(0, usable, self._frame_bytes):
            samples = np.frombuffer(data[start:start + self._frame_bytes], dtype="<i2").astype(np.float64)
            if float(np.sqrt(np.mean(samples * samples))) >= self._threshold:
                self._run += 1
                if self._run >= self._needed:
                    self.reset()
                    return True
            else:
                self._run = 0
        return False


class HandsFreePublisher(RoomPublisher):
    """The room publisher, with every delivery refused once the turn was interrupted."""

    def __init__(self, sink: "HandsFreeSession") -> None:
        super().__init__(sink)
        self._hands_free = sink

    def _gated(self, still_open: voice.StillOpen) -> voice.StillOpen:
        sink = self._hands_free
        return lambda: still_open() and not sink.turn_interrupted

    def publish_transcript(self, msg: voice.TranscriptMessage, *, still_open: voice.StillOpen) -> None:
        super().publish_transcript(msg, still_open=self._gated(still_open))

    def publish_reply(self, msg: voice.ReplyMessage, *, still_open: voice.StillOpen) -> None:
        if msg.notice == "speech_unavailable":
            self._hands_free.audio_failed = True  # the speech engine failed: the session falls back to text
        super().publish_reply(msg, still_open=self._gated(still_open))

    def play(self, audio: bytes, mime_type: str, *, still_open: voice.StillOpen) -> None:
        super().play(audio, mime_type, still_open=self._gated(still_open))


class HandsFreeSession(RoomSession):
    def __init__(self, room: voice.HandsFreeRoomPort, *, responder: voice.Responder, settings: VoiceSettings,
                 on_admitted: Callable[[str], None] | None = None) -> None:
        super().__init__(room, responder=responder, settings=settings)
        self._port: voice.HandsFreeRoomPort = room
        self._publisher = HandsFreePublisher(self)
        self._on_admitted = on_admitted
        self.admitted: str | None = None
        self._refused: set[str] = set()
        self.turn_interrupted = False  # read from the engine's worker thread: a plain flag, set on the loop thread
        self.audio_failed = False
        self.interruptions = 0
        self.fallback_reason: str | None = None
        self._barge_in = _BargeInDetector(16000, settings.energy_threshold, settings.min_speech_ms)
        self._responder = self._unless_interrupted(responder)

    def _unless_interrupted(self, responder: voice.Responder) -> voice.Responder:
        """An answer that comes back after the DG interrupted is never spoken: it gets no level, so no speech call."""
        def respond(request: voice.ResponderInput) -> voice.ResponderReply:
            reply = responder(request)
            return voice.ResponderReply(text=reply.text, level=None) if self.turn_interrupted else reply
        return respond

    def _session_options(self) -> dict[str, Any]:
        return {"speech_level_from_reply": True}

    # ---- admission ----

    def _admit(self, participant: str) -> bool:
        if participant == self.admitted:
            return True
        if participant in self._refused:
            return False
        if self.admitted is None and DIRECTOR_GENERAL in self._port.participant_roles(participant):
            self.admitted = participant
            if self._on_admitted is not None:
                self._on_admitted(participant)
            return True
        self._refused.add(participant)
        logger.info("hands-free participant refused")
        try:
            self._port.remove_participant(participant)
        except Exception as error:
            logger.warning("hands-free remove failed error=%s", type(error).__name__)
        return False

    # ---- the sink ----

    def on_audio(self, participant: str, pcm: bytes, sample_rate: int) -> None:
        try:
            if not self._admit(participant):
                self.discarded_frames += 1
                return
            if self.state is State.TURN:
                if sample_rate == 16000 and not len(pcm) % 2 and not self.turn_interrupted \
                        and self._barge_in.push(pcm):
                    self.interrupt()
                else:
                    self.discarded_frames += 1
                return
            before = self.state
            super().on_audio(participant, pcm, sample_rate)
            if before is State.OPEN and self.state is State.TURN:  # an utterance was taken: a new turn begins
                self.turn_interrupted = False
                self.audio_failed = False
                self._barge_in.reset()
                self._status("thinking")
        except Exception as error:
            self._fatal(error)

    def on_data(self, participant: str, topic: str, payload: bytes) -> None:
        try:
            if not self._admit(participant):
                logger.info("ignored client data from a refused participant topic=%s", topic[:64])
                return
            if topic == TOPIC_INTERRUPT:
                self.interrupt()
                return
            super().on_data(participant, topic, payload)
        except Exception as error:
            self._fatal(error)

    def on_participant_left(self, participant: str) -> None:
        self._refused.discard(participant)
        if participant == self.admitted:
            self._end("participant_left")

    # ---- interruption ----

    def interrupt(self) -> None:
        """At any moment: stop what is being said, forget what is queued, say so. A turn already running ends as
        cancelled (every delivery is refused from here on); one that is only listening is reset."""
        if self.state is State.ENDED:
            return
        self.interruptions += 1
        self.turn_interrupted = True
        self._port.clear_playback()
        if self.state is State.OPEN:
            self._segmenter.reset()
            self._room.discard_buffered_audio()
        for task in list(self._pending):
            task.cancel()
        self._status("interrupted")

    # ---- the turn ----

    async def _turn(self, clip: voice.AudioClip) -> None:
        try:
            result = await asyncio.to_thread(voice.handle_utterance, self.session, clip)
        except Exception as error:
            self._fatal(error)
            return
        if self.state is State.ENDED:
            return
        if result.outcome == "session_closed":
            self._end("send_unconfirmed")
            return
        if result.outcome in FALLBACK_OUTCOMES or self.audio_failed:
            self.fallback(result.outcome if result.outcome in FALLBACK_OUTCOMES else "speech_unavailable")
            return
        if self.state is State.TURN:
            self.state = State.OPEN
            self._segmenter.reset()
            self._barge_in.reset()
            self._room.discard_buffered_audio()
            self._status("listening", outcome=result.outcome)

    # ---- the fallback ----

    def fallback(self, reason: str) -> None:
        """Every audio failure ends here: `fallback_text` is the last message, the microphone is stopped and the
        port disconnects. The text box and the commands of the screen keep working."""
        if self.state is State.ENDED:
            return
        self.fallback_reason = reason
        language = "ar" if self._settings.recognition_locale.lower().startswith("ar") else "fr"
        payload = _encode({"type": "status", "state": "fallback_text", "notice": "fallback_text", "reason": reason,
                           "text": voice.notice_text("fallback_text", language)})
        self._end("fallback", final=(TOPIC_STATUS, payload))

    def _fatal(self, error: BaseException) -> None:
        logger.warning("hands-free fatal error=%s", type(error).__name__)
        self.fallback("fatal")

    def _end(self, reason: voice.EndReason, *, final: tuple[str, bytes] | None = None) -> None:
        if self.state is not State.ENDED:
            try:
                self._port.stop_listening()  # the microphone is no longer read, whatever the reason
            except Exception as error:
                logger.warning("hands-free stop listening failed error=%s", type(error).__name__)
        super()._end(reason, final=final)


def hands_free_settings(config: voice.HandsFreeConfig, transcribe_task: str, base: VoiceSettings | None = None) -> VoiceSettings:
    """The settings of a hands-free session: the level is fixed here, never read from the environment or a client."""
    base = base or get_voice_settings()
    return base.model_copy(update={
        "data_level": CONFIDENTIAL, "max_utterance_s": config.max_utterance_s,
        "end_silence_ms": config.end_silence_ms, "stt_task": transcribe_task})


async def run_hands_free_room(room: voice.HandsFreeRoomPort, *, config: voice.HandsFreeConfig, responder: voice.Responder,
                              transcribe_task: str = LOCAL_STT_TASK, settings: VoiceSettings | None = None,
                              on_admitted: Callable[[str], None] | None = None) -> None:
    """Run one hands-free session until it ends or the transport closes."""
    name = room.room_name
    if not name.startswith(config.room_prefix) or len(name) == len(config.room_prefix):
        language = "ar" if (settings or get_voice_settings()).recognition_locale.lower().startswith("ar") else "fr"
        refusal = _encode({"type": "status", "state": "refused", "notice": "voice_not_allowed",
                           "text": voice.notice_text("voice_not_allowed", language)})
        logger.info("hands-free room refused")
        room.close(final=(TOPIC_STATUS, refusal))
        await asyncio.wait({asyncio.ensure_future(room.wait_closed())}, timeout=CLOSE_WAIT_S)
        return
    sink = HandsFreeSession(room, responder=responder, settings=hands_free_settings(config, transcribe_task, settings),
                            on_admitted=on_admitted)
    await run_session(room, sink)
