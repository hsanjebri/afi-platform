"""voice room loop: one voice session over a RoomPort. A synchronous sink judges every frame on arrival.

The transport adapter calls `RoomSession.on_audio`, `on_data` and `on_participant_left` from the event loop
thread. They never await and never block: they judge, schedule and return. Nothing is buffered for a later
decision. A session ends for good on revocation, disconnect, a failed consent record, an unconfirmed send
cancellation or a fatal error; ending cancels every pending delivery and closes the port. The participant whose consent is accepted is the
bound one; audio never binds.

Client protocol (to_confirm; payloads are UTF-8 JSON of at most 1024 bytes, parsed strictly, anything else is
ignored and only its topic is logged; client data never sets the level, the locale, the actor or a task):
  in  afi.voice.consent     {"consent": true, "notice_version": "<v>"}
  in  afi.voice.revoke      any payload, from the bound participant: it always revokes
  out afi.voice.transcript  {"type": "transcript", "session_id", "text", "language"}
  out afi.voice.reply       {"type": "reply", "session_id", "text", "language", "spoken", "notice", "notice_text"}
  out afi.voice.status      {"type": "status", "state", "outcome"?, "notice"?, "text"?}
      state is one of "consent_recorded", "listening" (a turn finished, with its outcome), "ended" (final).

Nothing is kept: no audio and no text is stored, and a log line carries only the opaque session id, an outcome,
an end reason, counts and exception class names.
"""
import asyncio
import concurrent.futures
import enum
import hashlib
import json
import threading
import uuid
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from kernel.telemetry import get_logger
from modules.voice import contract as voice
from modules.voice.audio import UtteranceSegmenter, split_frames, wav_to_pcm
from modules.voice.settings import VoiceSettings, get_voice_settings

logger = get_logger("voice")

TOPIC_CONSENT = "afi.voice.consent"
TOPIC_REVOKE = "afi.voice.revoke"
TOPIC_TRANSCRIPT = "afi.voice.transcript"
TOPIC_REPLY = "afi.voice.reply"
TOPIC_STATUS = "afi.voice.status"

MAX_PAYLOAD_BYTES = 1024
FRAME_MS = 20
DRAIN_TIMEOUT_S = 5.0  # how long run_room waits for background work (audit writes, an unwinding turn) at the end
CLOSE_WAIT_S = 5.0  # how long run_room waits for the port to finish closing after an end


class State(enum.Enum):
    AWAITING = "AWAITING"
    RECORDING = "RECORDING"
    OPEN = "OPEN"
    TURN = "TURN"
    ENDED = "ENDED"


class _ConsentPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    consent: Literal[True]
    notice_version: str


def _encode(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def _parse(model: type[BaseModel], payload: bytes) -> BaseModel | None:
    if len(payload) > MAX_PAYLOAD_BYTES:
        return None
    try:
        return model.model_validate_json(payload)
    except (ValidationError, ValueError):
        return None


class RoomPublisher:
    """The engine's Publisher over the room's async sends. Called from the engine's worker thread."""

    def __init__(self, sink: "RoomSession") -> None:
        self._sink = sink

    def publish_transcript(self, msg: voice.TranscriptMessage, *, still_open: voice.StillOpen) -> None:
        payload = _encode({"type": "transcript", **msg.model_dump(mode="json")})
        self._send(lambda: self._sink._room.send_data(TOPIC_TRANSCRIPT, payload), still_open)

    def publish_reply(self, msg: voice.ReplyMessage, *, still_open: voice.StillOpen) -> None:
        payload = _encode({"type": "reply", **msg.model_dump(mode="json")})
        self._send(lambda: self._sink._room.send_data(TOPIC_REPLY, payload), still_open)

    def play(self, audio: bytes, mime_type: str, *, still_open: voice.StillOpen) -> None:
        try:
            pcm, rate = wav_to_pcm(audio)
            frames = split_frames(pcm, rate, FRAME_MS)
        except ValueError:
            raise voice.PublishFailed("the audio could not be read") from None
        for frame in frames:
            self._send(lambda frame=frame: self._sink._room.play_frame(frame, rate), still_open)

    def _send(self, make_coro: Callable[[], Coroutine[Any, Any, None]], still_open: voice.StillOpen) -> None:
        sink = self._sink
        settings = sink._settings
        done = threading.Event()  # set when the delivery task is finished, even one cancelled before its first step
        result: concurrent.futures.Future[None] = concurrent.futures.Future()
        tasks: list[asyncio.Task] = []

        async def runner() -> None:
            if not still_open():
                raise voice.TurnCancelled("not open")
            await make_coro()

        def finished(task: asyncio.Task) -> None:
            sink._pending.discard(task)
            done.set()
            try:
                if task.cancelled():
                    result.cancel()
                elif task.exception() is not None:
                    result.set_exception(task.exception())  # type: ignore[arg-type]
                else:
                    result.set_result(None)
            except concurrent.futures.InvalidStateError:  # the caller already gave up on it
                pass

        def start() -> None:
            task = sink._loop.create_task(runner())
            tasks.append(task)
            sink._pending.add(task)
            task.add_done_callback(finished)

        def cancel_task() -> None:
            for task in tasks:
                task.cancel()

        try:
            sink._loop.call_soon_threadsafe(start)
        except RuntimeError:  # the loop is closed
            raise voice.PublishFailed("the room loop is closed") from None
        try:
            result.result(timeout=settings.publish_timeout_s)
            return
        except (concurrent.futures.CancelledError, asyncio.CancelledError, voice.TransportClosed):
            raise voice.TurnCancelled("the delivery was cancelled") from None
        except voice.TurnCancelled:
            raise
        except TimeoutError:
            pass
        except Exception:
            raise voice.PublishFailed("the delivery failed") from None
        # timed out: cancel it, and confirm the cancellation before anything else can start
        if result.cancel():
            try:
                sink._loop.call_soon_threadsafe(cancel_task)
            except RuntimeError:
                pass
        elif result.done() and not result.cancelled() and result.exception() is None:
            return  # it completed just as the timeout fired
        if done.wait(settings.cancel_grace_s):
            raise voice.PublishFailed("the delivery timed out")
        closed = threading.Event()

        def close_now() -> None:
            try:
                sink._end("send_unconfirmed")
            finally:
                closed.set()

        try:
            sink._loop.call_soon_threadsafe(close_now)
            closed.wait(settings.cancel_grace_s)
        except RuntimeError:
            pass
        raise voice.SessionClosed("the cancellation was not confirmed")


class RoomSession:
    """The RoomSink: state is mutated only on the loop thread, by the sink callbacks and the done-callbacks."""

    def __init__(self, room: voice.RoomPort, *, responder: voice.Responder | None = None,
                 settings: VoiceSettings | None = None) -> None:
        self._room = room
        self._settings = settings or get_voice_settings()
        self._responder: voice.Responder = responder or voice.placeholder_responder
        self._loop = asyncio.get_running_loop()
        self._segmenter = UtteranceSegmenter(
            sample_rate=16000, energy_threshold=self._settings.energy_threshold,
            min_speech_ms=self._settings.min_speech_ms, end_silence_ms=self._settings.end_silence_ms,
            max_utterance_ms=int(self._settings.max_utterance_s * 1000))
        self.state = State.AWAITING
        self.session: Any = None
        self.end_reason: voice.EndReason | None = None
        self.discarded_frames = 0
        self._bound: str | None = None
        self._attempt: object | None = None
        self._consent_timer: asyncio.TimerHandle | None = None
        self._pending: set[asyncio.Task] = set()  # delivery tasks, cancelled at the end
        self._background: set[asyncio.Task] = set()  # consent write, turn, audit write: drained by run_room
        self._ended = asyncio.Event()
        self._publisher = RoomPublisher(self)

    # ---- the sink: sync, never awaits, never blocks ----

    def on_audio(self, participant: str, pcm: bytes, sample_rate: int) -> None:
        try:
            if (self.state is not State.OPEN or participant != self._bound
                    or sample_rate != self._segmenter.sample_rate or len(pcm) % 2):
                self.discarded_frames += 1  # judged here and now: never buffered for a later decision
                return
            utterances = self._segmenter.push(pcm)
            if utterances:
                self.state = State.TURN
                self._segmenter.reset()
                clip = voice.AudioClip(pcm=utterances[0], sample_rate=sample_rate)  # type: ignore[arg-type]
                self._spawn(self._turn(clip))
        except Exception as error:
            self._fatal(error)

    def on_data(self, participant: str, topic: str, payload: bytes) -> None:
        try:
            if topic == TOPIC_CONSENT:
                self._on_consent(participant, payload)
            elif topic == TOPIC_REVOKE:
                if participant == self._bound:  # whatever the payload: stopping is always the safe side
                    self._end("revoked")
            else:
                logger.info("ignored client data topic=%s", topic[:64])
        except Exception as error:
            self._fatal(error)

    def on_participant_left(self, participant: str) -> None:
        try:
            if participant == self._bound:
                self._end("participant_left")
        except Exception as error:
            self._fatal(error)

    # ---- consent ----

    def _on_consent(self, participant: str, payload: bytes) -> None:
        if self.state is State.ENDED:
            return  # the farewell already told the client; the port is closed
        if self._bound is not None and participant != self._bound:
            return
        parsed = _parse(_ConsentPayload, payload)
        if parsed is None:
            logger.info("ignored client data topic=%s", TOPIC_CONSENT)
            return
        if self.state is not State.AWAITING:
            return  # RECORDING: the single attempt is not restarted; OPEN or TURN: refused
        self._bind(participant)
        self.state = State.RECORDING
        attempt = self._attempt = object()
        consent = voice.Consent(notice_version=parsed.notice_version,  # type: ignore[attr-defined]
                                given_at=datetime.now(UTC))
        task = self._spawn(asyncio.to_thread(voice.record_consent, self.session, consent))
        task.add_done_callback(lambda done: self._on_grant_done(attempt, done))
        self._consent_timer = self._loop.call_later(self._settings.consent_timeout_s, self._on_consent_timeout, attempt)

    def _on_consent_timeout(self, attempt: object) -> None:
        """The consent record did not resolve in time: the session ends and a late success cannot open it."""
        if self.state is State.RECORDING and attempt is self._attempt:
            self._end("consent_failed")

    def _on_grant_done(self, attempt: object, task: asyncio.Task) -> None:
        succeeded = not task.cancelled() and task.exception() is None  # also marks a late failure as retrieved
        if self._consent_timer is not None:
            self._consent_timer.cancel()
        if self.state is State.ENDED:
            return
        if self.state is State.RECORDING and attempt is self._attempt and succeeded:
            self.state = State.OPEN
            self._segmenter.reset()
            self._room.discard_buffered_audio()
            self._status("consent_recorded")
            return
        self._end("consent_failed")

    def _bind(self, participant: str) -> None:
        if self._bound is not None:
            return
        self._bound = participant
        settings = self._settings
        config = voice.SessionConfig(
            session_id=uuid.uuid4().hex, level=settings.data_level, recognition_locale=settings.recognition_locale,
            actor="livekit:" + hashlib.sha256(participant.encode("utf-8")).hexdigest()[:16], actor_kind="user",
            product=settings.product, **self._session_options())
        self.session = voice.open_session(config, responder=self._responder, publisher=self._publisher,
                                          settings=settings)

    def _session_options(self) -> dict[str, Any]:
        """Extra `SessionConfig` fields; hands-free voice (#91) overrides this."""
        return {}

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
        if self.state is State.TURN:
            self.state = State.OPEN
            self._segmenter.reset()
            self._room.discard_buffered_audio()
            self._status("listening", outcome=result.outcome)

    # ---- the end ----

    def _fatal(self, error: BaseException) -> None:
        logger.warning("room fatal error=%s", type(error).__name__)
        self._end("fatal")

    def _end(self, reason: voice.EndReason, *, final: tuple[str, bytes] | None = None) -> None:
        """Synchronous and idempotent. The state is ENDED before anything else can run. `final` replaces the
        default farewell (hands-free voice sends `fallback_text` instead of `ended`)."""
        if self.state is State.ENDED:
            return
        self.state = State.ENDED
        self.end_reason = reason
        if self._consent_timer is not None:
            self._consent_timer.cancel()
        try:
            if self.session is not None:
                voice.end_session(self.session, reason)
            self._segmenter.reset()
            for task in list(self._pending):
                task.cancel()
            if final is None and reason != "participant_left":
                language = "ar" if self._settings.recognition_locale.lower().startswith("ar") else "fr"
                text = voice.notice_text("session_ended", language)
                final = (TOPIC_STATUS, _encode({"type": "status", "state": "ended", "notice": "session_ended",
                                                "text": text}))
            self._room.close(final=final)
        except Exception as error:
            logger.warning("room end error=%s", type(error).__name__)
        try:  # the audit entry never depends on the transport closing cleanly
            if self.session is not None:
                self._spawn(asyncio.to_thread(voice.record_revocation, self.session)).add_done_callback(
                    self._log_background_failure)
        except Exception as error:
            logger.warning("room end error=%s", type(error).__name__)
        finally:
            self._ended.set()
        logger.info("session=%s ended reason=%s discarded_frames=%d",
                    self.session.config.session_id if self.session is not None else "none", reason,
                    self.discarded_frames)

    # ---- helpers ----

    def _spawn(self, coro: Coroutine[Any, Any, Any]) -> asyncio.Task:
        task = self._loop.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        return task

    @staticmethod
    def _log_background_failure(task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception() is not None:
            logger.warning("background write failed error=%s", type(task.exception()).__name__)

    def _status(self, state: str, **extra: str) -> None:
        if self.state is State.ENDED:
            return
        payload = _encode({"type": "status", "state": state, **extra})
        task = self._loop.create_task(self._send_status(payload))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def _send_status(self, payload: bytes) -> None:
        if self.state is State.ENDED:
            return
        try:
            await self._room.send_data(TOPIC_STATUS, payload)
        except Exception as error:
            logger.warning("status send failed error=%s", type(error).__name__)


async def run_room(room: voice.RoomPort, *, responder: voice.Responder | None = None,
                   settings: VoiceSettings | None = None) -> None:
    """Run one voice session until it ends or the transport closes. Waits on tasks only."""
    await run_session(room, RoomSession(room, responder=responder, settings=settings))


async def run_session(room: voice.RoomPort, sink: RoomSession) -> None:
    """The run loop shared by `run_room` and the hands-free room (#91): attach, wait for the end, drain."""
    room.attach(sink)
    ended = asyncio.create_task(sink._ended.wait())
    closed = asyncio.create_task(room.wait_closed())
    try:
        await asyncio.wait({ended, closed}, return_when=asyncio.FIRST_COMPLETED)
        if not ended.done():
            sink._end("participant_left")  # the transport closed first
        elif not closed.done():
            await asyncio.wait({closed}, timeout=CLOSE_WAIT_S)  # let the farewell leave and the port disconnect
    finally:
        for task in (ended, closed):
            if not task.done():
                task.cancel()
        await asyncio.gather(ended, closed, return_exceptions=True)
        sink._end("fatal")  # no-op when ended; guarantees nothing outlives run_room if it was cancelled
        pending = {task for task in sink._background if not task.done()}
        if pending:
            await asyncio.wait(pending, timeout=DRAIN_TIMEOUT_S)
        leftovers = {task for task in pending | set(sink._pending) if not task.done()}
        for task in leftovers:
            task.cancel()
        if leftovers:  # a send that swallows its cancellation cannot hold the room: the port is closed
            await asyncio.wait(leftovers, timeout=sink._settings.cancel_grace_s)
