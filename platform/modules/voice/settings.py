"""voice settings: VOICE_* variables, read from the environment and the repo-root .env. Blank means not set."""
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT
from kernel.data_levels import DataLevel
from modules.voice.voices import DEFAULT_VOICES_FILE, LOCALE_PATTERN, Product


class VoiceSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VOICE_", env_file=REPO_ROOT / ".env", extra="ignore", populate_by_name=True
    )

    keep_audio: bool = False
    data_level: DataLevel | None = None

    recognition_locale: str = Field("ar-TN", pattern=LOCALE_PATTERN)
    # what a screen may ask for instead, for the same clip: French said by the DG is mangled by the ar-TN model
    alternate_locales: tuple[str, ...] = ("fr-FR",)
    max_utterance_s: float = Field(30, gt=0.5, le=55)
    min_speech_ms: int = Field(300, gt=0)
    end_silence_ms: int = Field(700, gt=0)
    energy_threshold: int = Field(500, ge=0)

    responder_timeout_s: float = Field(20, gt=0, le=120)
    publish_timeout_s: float = Field(5, gt=0, le=30)
    cancel_grace_s: float = Field(2, gt=0, le=10)
    consent_timeout_s: float = Field(10, gt=0, le=60)

    max_reply_chars: int = Field(600, ge=1, le=4000)
    stt_task: str = "voice.transcribe"
    tts_task: str = "voice.speak"

    consent_notice_version: str = "v1"
    voices_file: Path = DEFAULT_VOICES_FILE
    product: Product | None = None  # which product this voice worker serves: picks its voice per language

    livekit_url: str | None = Field(None, validation_alias=AliasChoices("VOICE_LIVEKIT_URL", "LIVEKIT_URL", "livekit_url"))
    livekit_api_key: SecretStr | None = Field(
        None, validation_alias=AliasChoices("VOICE_LIVEKIT_API_KEY", "LIVEKIT_API_KEY", "livekit_api_key")
    )
    livekit_api_secret: SecretStr | None = Field(
        None, validation_alias=AliasChoices("VOICE_LIVEKIT_API_SECRET", "LIVEKIT_API_SECRET", "livekit_api_secret")
    )

    @model_validator(mode="before")
    @classmethod
    def _blank_is_unset(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return {key: value for key, value in data.items() if not (isinstance(value, str) and not value.strip())}
        return data

    @field_validator("keep_audio")
    @classmethod
    def _audio_is_never_kept(cls, value: bool) -> bool:
        if value:
            raise ValueError("keep_audio cannot be enabled: nothing is kept")
        return value


@lru_cache
def get_voice_settings() -> VoiceSettings:
    return VoiceSettings()
