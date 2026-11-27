"""language: Language detection, Arabic normalisation and translation (fr / ar / en) (stub).

Translation goes through `inference`; detection and normalisation are local code.
"""
from typing import Literal

from pydantic import BaseModel

from kernel.health import ModuleHealth, stub_health

SCHEMA = None  # owns no tables
PLANNED = ['detect', 'normalize_arabic', 'translate']


LanguageCode = Literal["fr", "ar", "en"]


class Detection(BaseModel):
    language: LanguageCode
    confidence: float


class Translation(BaseModel):
    text: str
    source: LanguageCode
    target: LanguageCode


def detect(text: str) -> Detection:
    """Detect the language of a text."""
    from modules.language import service
    return service.detect(text)


def normalize_arabic(text: str) -> str:
    """Strip diacritics and unify letter variants for search."""
    from modules.language import service
    return service.normalize_arabic(text)


def translate(text: str, target: LanguageCode, source: LanguageCode | None = None) -> Translation:
    """Translate through the inference module."""
    from modules.language import service
    return service.translate(text, target, source)


def health() -> ModuleHealth:
    return stub_health(__name__.split('.')[1], SCHEMA, PLANNED)
