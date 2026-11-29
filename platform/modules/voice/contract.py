"""voice: speech to text, a spoken answer and the consent that comes first (the voice engine).

An utterance goes in as an in-memory clip; the engine transcribes it through inference, publishes the
transcript, asks an outside responder for the answer, and speaks the answer in the detected language.
Nothing is kept: no audio and no transcript on disk, in a table or in a log line. Unlabelled audio is
confidential. The engine never writes or alters a number: the reply is the responder's text, verbatim.

A session has one consent attempt and ends for good on revocation, disconnect or a failed consent record.
Importing this contract never imports the LiveKit SDK.
"""
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Literal, NamedTuple, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from kernel.data_levels import DataLevel
from kernel.health import ModuleHealth
from modules.language.contract import LanguageCode
from modules.voice.audio import SPEECH_RATES, duration_ms, wav_to_pcm
from modules.voice.settings import VoiceSettings, get_voice_settings
from modules.voice.speakable import SpeakDecision, decide_speakable
from modules.voice.voices import Product, VoiceChoice

if TYPE_CHECKING:
    from modules.voice.service import VoiceSession

__all__ = [
    "SCHEMA", "PLANNED", "FUNCTIONS", "SPEECH_RATES", "VoiceSettings", "get_voice_settings", "VoiceChoice",
    "Product",
    "AudioClip", "SessionConfig", "Consent", "Transcript", "ResponderInput", "TranscriptMessage",
    "ResponderReply", "ReplyMessage", "TurnResult", "Synthesis", "Phase", "EndReason", "TurnOutcome",
    "NoticeCode", "Responder", "StillOpen", "Publisher", "RoomSink", "RoomPort", "VoiceError",
    "ConsentNotRecorded", "SessionEnded", "TurnCancelled", "PublishFailed", "SessionClosed",
    "TransportClosed", "open_session", "record_consent", "end_session", "record_revocation",
    "revoke_consent", "phase", "has_consent", "handle_utterance", "transcribe", "synthesize",
    "voice_for", "placeholder_responder", "notice_text", "run_room", "livekit_entrypoint", "health",
    "wav_duration_ms", "push_to_talk", "UnsupportedAudio", "UnsupportedLocale", "UtteranceTooLong", "PushToTalkReply",
    "PUSH_TO_TALK_CEILING", "PushToTalkResult", "clip_from_wav", "max_turn_bytes", "transcribe_turn",
    "SpeakDecision", "decide_speakable", "HandsFreeRoomPort", "HandsFreeConfig", "run_hands_free_room",
    "VoiceSessionToken", "mint_session_token", "HandsFreeBinding", "HandsFreeFactory", "register_hands_free",
]

SCHEMA = None  # owns no tables
PLANNED: list[str] = []
FUNCTIONS = [
    "open_session", "record_consent", "end_session", "record_revocation", "revoke_consent", "phase",
    "has_consent", "handle_utterance", "transcribe", "synthesize", "voice_for", "placeholder_responder",
    "notice_text", "run_room", "livekit_entrypoint", "wav_duration_ms", "push_to_talk",
    "clip_from_wav", "max_turn_bytes", "transcribe_turn", "decide_speakable", "run_hands_free_room",
    "mint_session_token", "register_hands_free",
]

# the most sensitive level a push-to-talk turn may run at (#61, D1): raising it is a reviewed one-line change,
# made once a speech provider is formally cleared for internal data
PUSH_TO_TALK_CEILING: DataLevel = "public"

Phase = Literal["awaiting", "recording", "granted", "ended"]
EndReason = Literal["revoked", "participant_left", "consent_failed", "send_unconfirmed", "fatal", "fallback"]
TurnOutcome = Literal[
    "consent_required", "busy", "session_closed",
    "empty_audio", "too_long", "unsupported_audio",
    "voice_not_allowed", "stt_unavailable", "nothing_heard",
    "publish_failed", "cancelled", "responder_failed", "responder_timeout",
    "spoken", "text_only", "heard",
]
NoticeCode = Literal[
    "consent_required", "session_ended",
    "too_long", "unsupported_audio",
    "voice_not_allowed", "stt_unavailable", "nothing_heard",
    "responder_failed", "responder_timeout",
    "no_voice_for_language", "too_long_to_speak", "speech_unavailable",
    "not_spoken", "fallback_text",
]


class _PrivateModel(BaseModel):
    """Validation errors never carry the input (audio or text)."""

    model_config = ConfigDict(hide_input_in_errors=True)


class AudioClip(_PrivateModel):
    """One utterance: mono 16-bit little-endian PCM, held in memory only."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    pcm: bytes = Field(repr=False)
    sample_rate: Literal[8000, 16000, 24000, 48000] = 16000

    @property
    def duration_ms(self) -> int:
        return (len(self.pcm) // 2) * 1000 // self.sample_rate


class PushToTalkResult(_PrivateModel):
    """One push-to-talk turn: the transcript only when heard, otherwise the refusal and its plain notice."""

    outcome: Literal["heard", "consent_required", "empty_audio", "too_long", "unsupported_audio",
                     "voice_not_allowed", "stt_unavailable", "nothing_heard"]
    text: str | None = Field(None, repr=False)  # set only when outcome == "heard"
    language: LanguageCode | None = None
    notice: NoticeCode | None = None
    notice_text: str | None = Field(None, repr=False)


class SessionConfig(_PrivateModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    session_id: str = Field(min_length=1)  # opaque
    level: DataLevel | None = None  # None: unlabelled, so confidential
    recognition_locale: str
    actor: str = Field(min_length=1, repr=False)  # pseudonymous id, written to the audit trail only
    actor_kind: Literal["user", "api_client", "system"]
    product: Product | None = None  # None: the shared voice table
    # hands-free (#91): `level` covers the incoming audio only; the speech models see the reply at the level the
    # responder's code granted it (`ResponderReply.level`), and nothing is spoken without one
    speech_level_from_reply: bool = False


class Consent(_PrivateModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    notice_version: str = Field(min_length=1)
    given_at: AwareDatetime


class Transcript(_PrivateModel):
    text: str = Field(repr=False)
    language: LanguageCode | None = None  # detected by the language module
    audio_ms: int = Field(0, ge=0)


class ResponderInput(_PrivateModel):
    text: str = Field(repr=False)
    language: LanguageCode | None = None
    session_id: str
    level: DataLevel | None = None


class TranscriptMessage(_PrivateModel):
    session_id: str
    text: str = Field(repr=False)
    language: LanguageCode | None = None


class ResponderReply(_PrivateModel):
    text: str = Field(repr=False)
    level: DataLevel | None = None  # undeclared: confidential, so shown but never spoken by an external engine


class ReplyMessage(_PrivateModel):
    """What the client shows: the reply (or a plain notice) and, when one applies, the notice code."""

    session_id: str
    text: str = Field(repr=False)
    language: LanguageCode | None = None
    spoken: bool = False  # audio follows this message
    notice: NoticeCode | None = None
    notice_text: str | None = Field(None, repr=False)


class TurnResult(_PrivateModel):
    outcome: TurnOutcome
    language: LanguageCode | None = None
    spoken: bool = False
    timings_ms: dict[str, int] = Field(default_factory=dict)  # stt, responder, tts


class Synthesis(_PrivateModel):
    audio: bytes = Field(repr=False)
    mime_type: str
    voice_locale: str


class Responder(Protocol):
    """The answer step, supplied from outside. Called in a worker thread under a timeout."""

    def __call__(self, request: ResponderInput) -> ResponderReply: ...


StillOpen = Callable[[], bool]


class Publisher(Protocol):
    """Delivers to the client. Each method checks `still_open()` immediately before each delivery and raises
    TurnCancelled (no longer open), PublishFailed (delivery failed) or SessionClosed (cancellation unconfirmed)."""

    def publish_transcript(self, msg: TranscriptMessage, *, still_open: StillOpen) -> None: ...

    def publish_reply(self, msg: ReplyMessage, *, still_open: StillOpen) -> None: ...

    def play(self, audio: bytes, mime_type: str, *, still_open: StillOpen) -> None: ...


class RoomSink(Protocol):
    """What the transport calls. All three are sync, never block and never await."""

    def on_audio(self, participant: str, pcm: bytes, sample_rate: int) -> None: ...

    def on_data(self, participant: str, topic: str, payload: bytes) -> None: ...

    def on_participant_left(self, participant: str) -> None: ...


class RoomPort(Protocol):
    def attach(self, sink: RoomSink) -> None: ...

    def discard_buffered_audio(self) -> None: ...

    async def send_data(self, topic: str, payload: bytes) -> None: ...

    async def play_frame(self, pcm: bytes, sample_rate: int) -> None: ...

    def close(self, final: tuple[str, bytes] | None = None) -> None:
        """Sync and idempotent. From this call on the port refuses every later send_data and play_frame
        (TransportClosed) and discards any delivery a pending send attempts; then it delivers `final` once
        and disconnects."""
        ...

    async def wait_closed(self) -> None: ...


class HandsFreeConfig(_PrivateModel):
    """The limits of a hands-free session (#91). Never read from a client."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    room_prefix: str = Field("rassed-dg-", min_length=1)  # the only rooms the worker joins
    max_utterance_s: float = Field(30.0, gt=0.5, le=55)  # an utterance is cut here
    end_silence_ms: int = Field(700, gt=0)  # this much silence ends an utterance


class HandsFreeBinding(NamedTuple):
    """How one hands-free room is answered: the responder, and what to tell it once the Director General is admitted
    (the identity the signed token gave them: the actor of the briefing)."""

    responder: "Responder"
    on_admitted: Callable[[str], None]


HandsFreeFactory = Callable[[], HandsFreeBinding]


class VoiceSessionToken(_PrivateModel):
    """What the screen needs to join a hands-free session. `token` is a credential: never log it."""

    token: str = Field(repr=False)
    url: str
    room: str
    expires_at: AwareDatetime


class HandsFreeRoomPort(RoomPort, Protocol):
    """A room port for hands-free voice (#91): it also knows the room, who is in it and with which role, and can stop
    the playback, stop reading the microphone and remove a participant."""

    @property
    def room_name(self) -> str: ...

    def participant_roles(self, participant: str) -> frozenset[str]:
        """The roles the signed session token gave this participant; empty when unknown."""
        ...

    def clear_playback(self) -> None:
        """Drop the audio still queued for the client (sync, idempotent)."""
        ...

    def stop_listening(self) -> None:
        """Stop reading the participant's microphone (sync, idempotent)."""
        ...

    def remove_participant(self, participant: str) -> None:
        """Disconnect a participant from the room (sync; the disconnect itself may finish later)."""
        ...


class VoiceError(Exception):
    """Base class for voice failures. Messages never carry audio or text."""


class ConsentNotRecorded(VoiceError):
    """The consent attempt was refused or its record was not written; the gate stays closed."""


class SessionEnded(VoiceError):
    """The session is over for good; carries the plain notice to show."""

    notice: NoticeCode = "session_ended"


class TurnCancelled(VoiceError):
    """The session was no longer open when a delivery was about to happen."""


class PublishFailed(VoiceError):
    """A delivery failed."""


class SessionClosed(VoiceError):
    """A timed-out send could not be confirmed cancelled: the session ends."""


class UnsupportedAudio(VoiceError):
    """The clip is not a mono 16-bit WAV at a rate the speech engines accept."""


class UnsupportedLocale(VoiceError):
    """A recognition language other than `recognition_locale` or one of `alternate_locales`."""


class UtteranceTooLong(VoiceError):
    """The clip is longer than `max_utterance_s`."""


class PushToTalkReply(_PrivateModel):
    """What a push-to-talk turn hands back to the person who spoke: their own words, never stored."""

    text: str
    language: LanguageCode | None = None
    audio_ms: int = Field(0, ge=0)


class TransportClosed(VoiceError):
    """The port is closed and refuses every delivery."""


def push_to_talk(wav: bytes, *, actor: str, notice_version: str | None, locale: str | None = None,
                 settings: VoiceSettings | None = None) -> PushToTalkReply:
    """One push-to-talk turn from the console (#61): consent first, then the clip is transcribed through
    inference at `VOICE_DATA_LEVEL` (unset: confidential, so refused for an external engine).

    The consent is the notice version the screen showed; it must equal `consent_notice_version`, and its
    record (one audit entry per person and day) must be written before any audio is processed. Raises
    ConsentNotRecorded, UnsupportedAudio, UtteranceTooLong, or the inference errors. Nothing is kept.

    `locale` asks for another recognition language for the same clip (a second pass when the first transcript
    named no command); only `recognition_locale` and `alternate_locales` are accepted, else UnsupportedLocale."""
    from modules.voice import service
    return service.push_to_talk(wav, actor=actor, notice_version=notice_version, locale=locale, settings=settings)


def open_session(config: SessionConfig, *, responder: Responder, publisher: Publisher,
                 settings: VoiceSettings | None = None) -> "VoiceSession":
    """A new session, in phase `awaiting`: no audio is processed until the consent record is written."""
    from modules.voice import service
    return service.open_session(config, responder=responder, publisher=publisher, settings=settings)


def record_consent(session: "VoiceSession", consent: Consent) -> None:
    """The one consent attempt of a session: writes `voice.consent_granted` to the audit trail, and opens the gate
    only if that write appended a new entry. Raises SessionEnded (session over) or ConsentNotRecorded (second
    attempt, wrong notice version, failed or not-new record; the session then ends)."""
    from modules.voice import service
    service.record_consent(session, consent)


def end_session(session: "VoiceSession", reason: EndReason) -> None:
    """Close the gate for good: sync, in memory, no I/O, idempotent."""
    from modules.voice import service
    service.end_session(session, reason)


def record_revocation(session: "VoiceSession") -> bool:
    """Write `voice.consent_revoked`, after the grant write has resolved and only if it appended an entry.
    Blocks: call it from a background thread. False when nothing was written."""
    from modules.voice import service
    return service.record_revocation(session)


def revoke_consent(session: "VoiceSession") -> bool:
    """`end_session(session, "revoked")`, then `record_revocation`. Blocks on the audit write."""
    from modules.voice import service
    return service.revoke_consent(session)


def phase(session: "VoiceSession") -> Phase:
    from modules.voice import service
    return service.phase(session)


def has_consent(session: "VoiceSession") -> bool:
    """True only in phase `granted`."""
    from modules.voice import service
    return service.has_consent(session)


def handle_utterance(session: "VoiceSession", clip: AudioClip) -> TurnResult:
    """One turn, from audio to spoken reply. Each step runs only if the one before succeeded; the phase is checked
    before every output."""
    from modules.voice import service
    return service.handle_utterance(session, clip)


def transcribe(clip: AudioClip, *, level: DataLevel | None = None, locale: str | None = None,
               settings: VoiceSettings | None = None) -> Transcript:
    """Speech to text through inference at `level` (None: confidential), then language detection.
    Raises the inference errors (PolicyBlocked, NoModelAvailable, ...); an empty text means nothing was heard."""
    from modules.voice import service
    return service.transcribe(clip, level=level, locale=locale, settings=settings)


def synthesize(text: str, language: LanguageCode | None, *, level: DataLevel | None = None,
               settings: VoiceSettings | None = None, product: Product | None = None) -> Synthesis | None:
    """Text to speech in the voice configured for `language` (and `product`) through inference at `level`
    (None: confidential). None when no voice is configured. Raises the inference errors."""
    from modules.voice import service
    return service.synthesize(text, language, level=level, settings=settings, product=product)


def wav_duration_ms(data: bytes) -> int:
    """Duration of a mono 16-bit RIFF WAV (rates in `WAV_READ_RATES`), in whole milliseconds rounded down.
    Raises ValueError for anything else."""
    pcm, rate = wav_to_pcm(data)
    return duration_ms(pcm, rate)


def voice_for(language: LanguageCode | None, settings: VoiceSettings | None = None, *,
              product: Product | None = None) -> VoiceChoice | None:
    """The configured voice for a language, with `product`'s override if any, or None: never a fallback to
    another language."""
    from modules.voice import service
    return service.voice_for(language, settings, product=product)


def placeholder_responder(request: ResponderInput) -> ResponderReply:
    """A fixed sentence in French or Arabic at level `public`, with no digit; for wiring checks only."""
    from modules.voice import service
    return service.placeholder_responder(request)


def clip_from_wav(data: bytes) -> AudioClip:
    """Mono 16-bit WAV to an AudioClip. Raises ValueError (the caller maps it to `unsupported_audio`)."""
    from modules.voice import push_to_talk
    return push_to_talk.clip_from_wav(data)


def max_turn_bytes(settings: VoiceSettings | None = None) -> int:
    """The largest WAV body a push-to-talk turn may send: a 44-byte header plus `max_utterance_s` of 16 kHz mono
    16-bit audio, rounded down."""
    from modules.voice import push_to_talk
    return push_to_talk.max_turn_bytes(settings)


def transcribe_turn(clip: AudioClip, *, actor: str, notice_version: str, settings: VoiceSettings | None = None,
                    now: Callable[[], datetime] | None = None) -> PushToTalkResult:
    """One stateless push-to-talk turn: the notice version checked, the consent recorded (once per actor, notice and
    Tunis day), the configured level held under PUSH_TO_TALK_CEILING, then speech to text. Never raises for a refusal;
    keeps neither audio nor text."""
    from modules.voice import push_to_talk
    return push_to_talk.transcribe_turn(clip, actor=actor, notice_version=notice_version, settings=settings, now=now)


def notice_text(code: NoticeCode, language: LanguageCode | Literal["fr", "ar"] | None) -> str:
    """The fixed plain notice; Arabic varieties and "ar" get Arabic, everything else French."""
    from modules.voice import service
    return service.notice_text(code, language)


async def run_room(room: RoomPort, *, responder: Responder | None = None,
                   settings: VoiceSettings | None = None) -> None:
    """Run one voice session over a room port (delegates to modules.voice.room)."""
    from modules.voice import room as room_module
    await room_module.run_room(room, responder=responder, settings=settings)


def mint_session_token(*, actor_id: str, actor_roles: Sequence[str], now: datetime,
                       settings: VoiceSettings | None = None) -> VoiceSessionToken:
    """A 10-minute LiveKit token for the Director General's hands-free session: one `rassed-dg-` room, the microphone
    as the only published source, the role in a signed attribute. Raises PermissionError for any other role and
    `token.SessionTokenUnavailable` (a VoiceError) when the LiveKit URL, key or secret is not set. Never logged."""
    from modules.voice import token
    return token.mint_session_token(actor_id=actor_id, actor_roles=actor_roles, now=now, settings=settings)


async def run_hands_free_room(room: "HandsFreeRoomPort", *, config: HandsFreeConfig, responder: Responder,
                              transcribe_task: str = "voice.transcribe_local", settings: VoiceSettings | None = None,
                              on_admitted: Callable[[str], None] | None = None) -> None:
    """Run one hands-free session for the Director General (delegates to modules.voice.hands_free): admission,
    local-only transcription, interruption and the fallback to text. The level is fixed at confidential."""
    from modules.voice import hands_free
    await hands_free.run_hands_free_room(room, config=config, responder=responder, transcribe_task=transcribe_task,
                                         settings=settings, on_admitted=on_admitted)


def register_hands_free(factory: HandsFreeFactory | None) -> None:
    """Called by the composition root: how a `rassed-dg-` room is answered. Without it the worker refuses those rooms."""
    from modules.voice import livekit_adapter
    livekit_adapter.register_hands_free(factory)


async def livekit_entrypoint(ctx) -> None:
    """The livekit-agents job entry point (delegates to modules.voice.livekit_adapter; imports the SDK lazily)."""
    from modules.voice import livekit_adapter
    await livekit_adapter.livekit_entrypoint(ctx)


def health() -> ModuleHealth:
    return ModuleHealth(module="voice", status="ok", db_schema=SCHEMA,
                        details={"functions": FUNCTIONS, "keeps_audio": False})
