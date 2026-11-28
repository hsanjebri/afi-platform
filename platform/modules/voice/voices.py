"""voice table: the speech voice for each detected language. A language with no voice has no entry."""
from pathlib import Path
from typing import get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field

from modules.language.contract import LanguageCode

DEFAULT_VOICES_FILE = Path(__file__).with_name("voices.yaml")
LOCALE_PATTERN = r"^[a-z]{2,3}-[A-Z]{2}$"
VOICE_PATTERN = r"^[a-z]{2,3}-[A-Z]{2}-[A-Za-z0-9]+$"


class VoiceChoice(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    locale: str = Field(pattern=LOCALE_PATTERN)
    voice: str = Field(pattern=VOICE_PATTERN)


def load_voices(path: Path | None = None) -> dict[str, VoiceChoice]:
    """Read the voice table; raises ValueError on a bad file, an unknown language key or a bad pattern."""
    raw = yaml.safe_load(Path(path or DEFAULT_VOICES_FILE).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("voices"), dict):
        raise ValueError("voices file needs a 'voices' mapping")
    known = set(get_args(LanguageCode))
    voices: dict[str, VoiceChoice] = {}
    for language, entry in raw["voices"].items():
        if language not in known:
            raise ValueError(f"unknown language key: {language!r}")
        voices[language] = VoiceChoice.model_validate(entry)  # ValidationError is a ValueError
    return voices


def voice_for(language: LanguageCode | None, voices: dict[str, VoiceChoice]) -> VoiceChoice | None:
    """The configured voice, or None ("no voice"): never a guess, never a fallback to another language."""
    if language is None:
        return None
    return voices.get(language)
