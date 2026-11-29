"""Shared fixtures for the push-to-talk tests: settings at a level, a unique actor, a fixed clock and audio built in code."""
import uuid
from datetime import UTC, datetime

from modules.audit import contract as audit
from modules.voice import contract as voice
from modules.voice.settings import VoiceSettings
from modules.voice.tests.audio_gen import tone

NOW = datetime(2026, 1, 15, 10, 0, tzinfo=UTC)  # winter: Africa/Tunis is UTC+1 all year


def settings(level: str | None = "public", **overrides) -> VoiceSettings:
    return VoiceSettings(_env_file=None, data_level=level, **overrides)


def new_actor() -> str:
    """A fresh actor per test: the audit memory store is shared, and consent entries are keyed by actor."""
    return f"ptt-actor-{uuid.uuid4().hex}"


def speech(ms: int = 600, rate: int = 16000) -> voice.AudioClip:
    return voice.AudioClip(pcm=tone(ms, sample_rate=rate), sample_rate=rate)


def samples(count: int, rate: int = 16000) -> voice.AudioClip:
    """A clip of exactly `count` samples (silence: the speech to text fake does not listen)."""
    return voice.AudioClip(pcm=bytes(2 * count), sample_rate=rate)


def turn(clip: voice.AudioClip | None = None, *, actor: str | None = None, notice_version: str = "v1",
         level: str | None = "public", now: datetime = NOW, **overrides) -> voice.PushToTalkResult:
    return voice.transcribe_turn(clip or speech(), actor=actor or new_actor(), notice_version=notice_version,
                                 settings=settings(level, **overrides), now=lambda: now)


def consents_of(actor: str) -> list[audit.AuditEvent]:
    return audit.list_events(target=f"voice_actor:{actor}")
