"""voice: Speech to text and text to speech for the voice entry point (stub).
"""
from pydantic import BaseModel

from kernel.health import ModuleHealth, stub_health

SCHEMA = None  # owns no tables
PLANNED = ['transcribe', 'synthesize']


class Transcript(BaseModel):
    text: str
    language: str
    duration_s: float


def transcribe(audio: bytes, language: str | None = None) -> Transcript:
    """Speech to text."""
    from modules.voice import service
    return service.transcribe(audio, language)


def synthesize(text: str, language: str) -> bytes:
    """Text to speech (audio bytes)."""
    from modules.voice import service
    return service.synthesize(text, language)


def health() -> ModuleHealth:
    return stub_health(__name__.split('.')[1], SCHEMA, PLANNED)
