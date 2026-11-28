"""Fakes for the voice engine tests: a recording publisher, scripted responders, inference and language
patches, and a delayed audit write over the real memory store. No audio file, no network."""
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from modules.audit import contract as audit
from modules.inference import contract as inference
from modules.language import contract as language_module
from modules.voice import contract as voice
from modules.voice import service
from modules.voice.audio import pcm_to_wav
from modules.voice.settings import VoiceSettings
from modules.voice.tests.audio_gen import tone

TRANSCRIPT_TEXT = "marker-transcript-text"
REPLY_TEXT = "marker-reply-text"


def until(pred: Callable[[], bool], timeout: float = 5.0) -> None:
    """Wait for a condition, polling every 10 ms; never asserts a duration."""
    end = time.monotonic() + timeout
    while not pred():
        if time.monotonic() > end:
            raise AssertionError("condition not reached within the bound")
        time.sleep(0.01)


def clip(ms: int = 600, sample_rate: int = 16000) -> voice.AudioClip:
    return voice.AudioClip(pcm=tone(ms, sample_rate=sample_rate), sample_rate=sample_rate)


class RecordingPublisher:
    """Records every delivery in order, and honours still_open like the real publishers."""

    def __init__(self) -> None:
        self.events: list[tuple[str, Any]] = []
        self.fail: dict[str, BaseException] = {}  # kind -> exception to raise instead of delivering
        self.after: dict[str, Callable[[], None]] = {}  # kind -> hook run just before the still_open check
        self.lock = threading.Lock()

    def _deliver(self, kind: str, payload: Any, still_open: voice.StillOpen) -> None:
        hook = self.after.get(kind)
        if hook is not None:
            hook()
        if not still_open():
            raise voice.TurnCancelled("not open")
        if kind in self.fail:
            raise self.fail[kind]
        with self.lock:
            self.events.append((kind, payload))

    def publish_transcript(self, msg, *, still_open) -> None:
        self._deliver("transcript", msg, still_open)

    def publish_reply(self, msg, *, still_open) -> None:
        self._deliver("reply", msg, still_open)

    def play(self, audio, mime_type, *, still_open) -> None:
        self._deliver("play", (audio, mime_type), still_open)

    def kinds(self) -> list[str]:
        with self.lock:
            return [kind for kind, _ in self.events]

    def of(self, kind: str) -> list[Any]:
        with self.lock:
            return [payload for k, payload in self.events if k == kind]


class FixedResponder:
    def __init__(self, text: str = REPLY_TEXT, level: str | None = "public") -> None:
        self.text, self.level = text, level
        self.calls: list[voice.ResponderInput] = []

    def __call__(self, request: voice.ResponderInput) -> voice.ResponderReply:
        self.calls.append(request)
        return voice.ResponderReply(text=self.text, level=self.level)


class BlockingResponder:
    """Blocks until `release` is set; `started` is set when it was called."""

    def __init__(self, release: threading.Event, text: str = REPLY_TEXT, level: str | None = "public") -> None:
        self.release, self.text, self.level = release, text, level
        self.started = threading.Event()
        self.calls = 0

    def __call__(self, request: voice.ResponderInput) -> voice.ResponderReply:
        self.calls += 1
        self.started.set()
        self.release.wait(10)
        return voice.ResponderReply(text=self.text, level=self.level)


def _usage() -> inference.CallUsage:
    return inference.CallUsage(provider="fake", model="m", latency_ms=1, trace_id="t")


class InferenceLog:
    def __init__(self) -> None:
        self.transcribe_requests: list[inference.TranscribeRequest] = []
        self.speak_requests: list[inference.SpeakRequest] = []


def patch_inference(monkeypatch, *, text: str = TRANSCRIPT_TEXT, transcribe_error: BaseException | None = None,
                    speak_error: BaseException | None = None, enforce_clearance: str | None = None) -> InferenceLog:
    """Replace inference.transcribe and inference.speak. `enforce_clearance` makes both raise PolicyBlocked when
    the request's effective level is above it, like an external engine would."""
    log = InferenceLog()
    order = inference.DATA_LEVELS

    def check(task: str, level) -> None:
        effective = inference.effective_level(level)
        if enforce_clearance is not None and order.index(effective) > order.index(enforce_clearance):
            raise inference.PolicyBlocked(task, effective, enforce_clearance)  # type: ignore[arg-type]

    def transcribe(request):
        log.transcribe_requests.append(request)
        check(request.task, request.level)
        if transcribe_error is not None:
            raise transcribe_error
        return inference.Transcription(task=request.task, text=text, language=None, usage=_usage())

    def speak(request):
        log.speak_requests.append(request)
        check(request.task, request.level)
        if speak_error is not None:
            raise speak_error
        return inference.Speech(task=request.task, audio=pcm_to_wav(tone(40), 16000), mime_type="audio/wav",
                                usage=_usage())

    monkeypatch.setattr(inference, "transcribe", transcribe)
    monkeypatch.setattr(inference, "speak", speak)
    return log


SCRIPTS = {"fr": "Latn", "en": "Latn", "de": "Latn", "tr": "Latn", "ar": "Arab", "arq": "Arab", "ayl": "Arab",
           "aeb": "Arab"}


def patch_detect(monkeypatch, lang: str | None = "fr") -> list[Any]:
    """Replace language.detect; returns the list of levels it was called with."""
    levels: list[Any] = []

    def detect(text, *, level=None, use_model=True):
        levels.append(level)
        if lang is None:
            return language_module.Detection(language=None, script=None, confidence=0.0, low_confidence=True,
                                             decided_by="none", model_status="not_needed", mixed=False)
        return language_module.Detection(language=lang, script=SCRIPTS[lang], confidence=0.9,
                                         low_confidence=False, decided_by="code", model_status="not_needed",
                                         mixed=False)

    monkeypatch.setattr(language_module, "detect", detect)
    return levels


def config(session_id: str = "s-1", level: str | None = "internal", actor: str = "pseudo-actor-1",
           product: str | None = None) -> voice.SessionConfig:
    return voice.SessionConfig(session_id=session_id, level=level, recognition_locale="ar-TN", actor=actor,
                               actor_kind="user", product=product)


def consent(version: str = "v1") -> voice.Consent:
    return voice.Consent(notice_version=version, given_at=datetime.now(UTC))


def make_session(*, responder=None, publisher=None, level: str | None = "internal", granted: bool = True,
                 session_id: str = "s-1", actor: str = "pseudo-actor-1", product: str | None = None, **overrides):
    """A session with a recording publisher; consent is recorded unless granted=False."""
    publisher = publisher or RecordingPublisher()
    responder = responder or FixedResponder()
    settings = VoiceSettings(_env_file=None, **{"responder_timeout_s": 0.2, **overrides})
    session = service.open_session(config(session_id, level, actor, product), responder=responder, publisher=publisher,
                                   settings=settings)
    if granted:
        voice.record_consent(session, consent())
    return session, publisher


class DelayGate(threading.Event):
    """Set it to let the blocked write through; `entered` is set once a blocked call has arrived."""

    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()


def delayed_audit(monkeypatch, block_action: str = "voice.consent_granted") -> DelayGate:
    """Wrap the real audit.record: a call for `block_action` blocks until the returned event is set, then calls
    through to the real store."""
    gate = DelayGate()
    real = audit.record

    def record(event, *args, **kwargs):
        if event.action == block_action:
            gate.entered.set()
            gate.wait(10)
        return real(event, *args, **kwargs)

    monkeypatch.setattr(audit, "record", record)
    return gate


def history(session_id: str) -> list[audit.AuditEvent]:
    """The session's audit entries in append order (the store lists most recent first)."""
    return list(reversed(audit.list_events(target=f"voice_session:{session_id}")))


def actions(session_id: str) -> list[str]:
    return [event.action for event in history(session_id)]
