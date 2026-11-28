"""voice table: the speech voice for each detected language, with per-product overrides.

A language with no voice has no entry. A product override replaces the shared voice for that language only,
including its provider-specific voices: an override that names one provider repeats the whole dictionary.
"""
from pathlib import Path
from typing import Literal, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field

from modules.inference.contract import Provider, ProviderVoice
from modules.language.contract import LanguageCode

DEFAULT_VOICES_FILE = Path(__file__).with_name("voices.yaml")
LOCALE_PATTERN = r"^[a-z]{2,3}-[A-Z]{2}$"
VOICE_PATTERN = r"^[a-z]{2,3}-[A-Z]{2}-[A-Za-z0-9]+$"

Product = Literal["dalila", "rassed"]


class VoiceChoice(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    locale: str = Field(pattern=LOCALE_PATTERN)
    voice: str = Field(pattern=VOICE_PATTERN)
    # A fallback provider's own voice name, e.g. {tapra: youssef}; the primary model receives `voice`.
    provider_voices: dict[Provider, ProviderVoice] = Field(default_factory=dict)


def load_voices(path: Path | None = None, product: Product | None = None) -> dict[str, VoiceChoice]:
    """Read the voice table, with `product`'s overrides applied when given.

    Raises ValueError on a bad file, an unknown language or product key, or a bad pattern."""
    raw = yaml.safe_load(Path(path or DEFAULT_VOICES_FILE).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("voices"), dict):
        raise ValueError("voices file needs a 'voices' mapping")
    voices = _table(raw["voices"])
    products = raw.get("products") or {}
    if not isinstance(products, dict):
        raise ValueError("'products' must be a mapping")
    known_products = set(get_args(Product))
    overrides: dict[str, dict[str, VoiceChoice]] = {}
    for name, table in products.items():
        if name not in known_products:
            raise ValueError(f"unknown product key: {name!r}")
        if not isinstance(table, dict):
            raise ValueError(f"product {name!r} needs a mapping of languages")
        overrides[name] = _table(table)
    if product is not None:
        if product not in known_products:
            raise ValueError(f"unknown product: {product!r}")
        voices.update(overrides.get(product, {}))
    return voices


def _table(entries: dict) -> dict[str, VoiceChoice]:
    known = set(get_args(LanguageCode))
    table: dict[str, VoiceChoice] = {}
    for language, entry in entries.items():
        if language not in known:
            raise ValueError(f"unknown language key: {language!r}")
        table[language] = VoiceChoice.model_validate(entry)  # ValidationError is a ValueError
    return table


def voice_for(language: LanguageCode | None, voices: dict[str, VoiceChoice]) -> VoiceChoice | None:
    """The configured voice, or None ("no voice"): never a guess, never a fallback to another language."""
    if language is None:
        return None
    return voices.get(language)
