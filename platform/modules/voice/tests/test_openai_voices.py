"""The OpenAI voice each language gets (#241): the table names one for fr, ar and en, and none for derja.

The table is data: a product override replaces the whole choice, provider_voices included, so every
product block that names a language must repeat its OpenAI voice or the OpenAI adapter refuses it and
another provider answers without an error.
"""
import re

import pytest

from modules.voice.voices import load_voices, voice_for

# The set the OpenAI adapter accepts (#247). Unit B replaces this with `inference.contract.OPENAI_VOICES`.
KNOWN_OPENAI_VOICES = frozenset(
    {"alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer", "verse"})
PRODUCTS = (None, "rassed", "dalila")
LANGUAGES = ("fr", "ar", "en")
VOICE_NAME = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")


def test_french_voice_is_openai_voice():
    assert voice_for("fr", load_voices()).provider_voices["openai"] == "coral"


def test_arabic_voice_is_openai_voice():
    assert voice_for("ar", load_voices()).provider_voices["openai"] == "sage"


def test_english_voice_is_openai_voice():
    assert voice_for("en", load_voices()).provider_voices["openai"] == "alloy"


@pytest.mark.parametrize("product", PRODUCTS)
@pytest.mark.parametrize("language", LANGUAGES)
def test_every_product_override_keeps_openai_entry(product, language):
    choice = voice_for(language, load_voices(product=product))
    assert choice.provider_voices["openai"] in KNOWN_OPENAI_VOICES


def test_dalila_arabic_override_does_not_lose_openai():
    choice = voice_for("ar", load_voices(product="dalila"))
    assert choice.voice == "ar-TN-ReemNeural"
    assert choice.provider_voices == {"openai": "sage"}


@pytest.mark.parametrize("product,tapra", [("rassed", "youssef"), ("dalila", "zeineb"), (None, "zeineb")])
def test_derja_has_no_openai_voice_and_keeps_tapra(product, tapra):
    choice = voice_for("aeb", load_voices(product=product))
    assert "openai" not in choice.provider_voices
    assert choice.provider_voices == {"tapra": tapra}


@pytest.mark.parametrize("product", PRODUCTS)
def test_openai_voice_names_are_wellformed_and_known(product):
    voices = load_voices(product=product)
    names = [choice.provider_voices["openai"] for language, choice in voices.items() if language != "aeb"]
    assert names
    for name in names:
        assert VOICE_NAME.fullmatch(name), name
        assert name in KNOWN_OPENAI_VOICES, name
