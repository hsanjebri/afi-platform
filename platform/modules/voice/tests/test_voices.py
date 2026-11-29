import pytest
from pydantic import ValidationError

from modules.voice.voices import VoiceChoice, load_voices, voice_for


def test_shipped_voices_load_and_are_to_confirm(tmp_path):
    import yaml

    from modules.voice.voices import DEFAULT_VOICES_FILE

    raw = yaml.safe_load(DEFAULT_VOICES_FILE.read_text(encoding="utf-8"))
    assert raw["version"] == 1 and raw["to_confirm"] is True
    voices = load_voices()
    assert voices == {
        "fr": VoiceChoice(locale="fr-FR", voice="fr-FR-DeniseNeural", provider_voices={"openai": "coral"}),
        "ar": VoiceChoice(locale="ar-SA", voice="ar-SA-ZariyahNeural", provider_voices={"openai": "sage"}),
        "aeb": VoiceChoice(locale="ar-TN", voice="ar-TN-ReemNeural", provider_voices={"tapra": "zeineb"}),
        "en": VoiceChoice(locale="en-US", voice="en-US-JennyNeural", provider_voices={"openai": "alloy"}),
    }
    assert voice_for("aeb", voices).voice == "ar-TN-ReemNeural"


def test_unconfigured_languages_return_none():
    voices = load_voices()
    for language in ("de", "tr", "arq", "ayl", None):
        assert voice_for(language, voices) is None
    assert voice_for("fr", {}) is None


def _file(tmp_path, body):
    path = tmp_path / "v.yaml"
    path.write_text(body, encoding="utf-8")
    return path


def test_bad_language_key_rejected(tmp_path):
    with pytest.raises(ValueError, match="unknown language"):
        load_voices(_file(tmp_path, "voices:\n  xx:\n    locale: fr-FR\n    voice: fr-FR-DeniseNeural\n"))
    with pytest.raises(ValueError):
        load_voices(_file(tmp_path, "version: 1\n"))


@pytest.mark.parametrize(
    "locale,voice",
    [("fr_FR", "fr-FR-DeniseNeural"), ("fr-FR", "Denise"), ("fr-FR", "fr-FR-Denise Neural"), ("FR-fr", "fr-FR-X")],
)
def test_bad_voice_pattern_rejected(tmp_path, locale, voice):
    with pytest.raises(ValidationError):
        load_voices(_file(tmp_path, f"voices:\n  fr:\n    locale: {locale}\n    voice: {voice!r}\n"))


# ---- per-product voices (#195) ----

SHARED = {
    "fr": VoiceChoice(locale="fr-FR", voice="fr-FR-DeniseNeural", provider_voices={"openai": "coral"}),
    "ar": VoiceChoice(locale="ar-SA", voice="ar-SA-ZariyahNeural", provider_voices={"openai": "sage"}),
    "en": VoiceChoice(locale="en-US", voice="en-US-JennyNeural", provider_voices={"openai": "alloy"}),
}


@pytest.mark.parametrize("product,tunisian,tapra", [("rassed", "ar-TN-HediNeural", "youssef"),
                                                    ("dalila", "ar-TN-ReemNeural", "zeineb")])
def test_shipped_tunisian_voice_per_product(product, tunisian, tapra):
    voices = load_voices(product=product)
    dalila_arabic = ({"ar": VoiceChoice(locale="ar-TN", voice="ar-TN-ReemNeural", provider_voices={"openai": "sage"})}
                     if product == "dalila" else {})
    assert voices == {**SHARED, **dalila_arabic,
                      "aeb": VoiceChoice(locale="ar-TN", voice=tunisian, provider_voices={"tapra": tapra})}
    assert voice_for("aeb", voices).voice == tunisian
    for language in ("de", "tr", "arq", "ayl", None):
        assert voice_for(language, voices) is None


def test_no_product_keeps_the_shared_table():
    assert load_voices(product=None) == load_voices()
    assert load_voices()["aeb"].voice == "ar-TN-ReemNeural"


def test_product_without_override_keeps_the_shared_table(tmp_path):
    body = (
        "voices:\n  aeb:\n    locale: ar-TN\n    voice: ar-TN-ReemNeural\n"
        "products:\n  rassed:\n    aeb:\n      locale: ar-TN\n      voice: ar-TN-HediNeural\n"
    )
    path = _file(tmp_path, body)
    assert load_voices(path, "dalila") == {"aeb": VoiceChoice(locale="ar-TN", voice="ar-TN-ReemNeural")}
    assert load_voices(path, "rassed") == {"aeb": VoiceChoice(locale="ar-TN", voice="ar-TN-HediNeural")}


def test_override_adds_a_language_only_for_its_product(tmp_path):
    body = (
        "voices:\n  fr:\n    locale: fr-FR\n    voice: fr-FR-DeniseNeural\n"
        "products:\n  rassed:\n    aeb:\n      locale: ar-TN\n      voice: ar-TN-HediNeural\n"
    )
    path = _file(tmp_path, body)
    assert voice_for("aeb", load_voices(path, "rassed")).voice == "ar-TN-HediNeural"
    assert voice_for("aeb", load_voices(path, "dalila")) is None
    assert voice_for("aeb", load_voices(path)) is None


@pytest.mark.parametrize("products,message", [
    ("  other:\n    aeb:\n      locale: ar-TN\n      voice: ar-TN-HediNeural\n", "unknown product key"),
    ("  rassed:\n    xx:\n      locale: ar-TN\n      voice: ar-TN-HediNeural\n", "unknown language"),
    ("  rassed: ar-TN-HediNeural\n", "needs a mapping"),
    ("  - rassed\n", "must be a mapping"),
])
def test_bad_products_section_rejected(tmp_path, products, message):
    body = "voices:\n  fr:\n    locale: fr-FR\n    voice: fr-FR-DeniseNeural\nproducts:\n" + products
    with pytest.raises(ValueError, match=message):
        load_voices(_file(tmp_path, body))


def test_bad_product_voice_pattern_rejected(tmp_path):
    body = (
        "voices: {}\n"
        "products:\n  rassed:\n    aeb:\n      locale: ar-TN\n      voice: Hedi\n"
    )
    with pytest.raises(ValidationError):
        load_voices(_file(tmp_path, body))


def test_unknown_product_argument_rejected():
    with pytest.raises(ValueError, match="unknown product"):
        load_voices(product="mobile")  # type: ignore[arg-type]


# ---- the Tapra derja fallback voice per product (#197) ----

@pytest.mark.parametrize("product,tapra", [("rassed", "youssef"), ("dalila", "zeineb"), (None, "zeineb")])
def test_tapra_voice_per_product(product, tapra):
    assert voice_for("aeb", load_voices(product=product)).provider_voices == {"tapra": tapra}


@pytest.mark.parametrize("language", ["fr", "ar", "en"])
def test_no_tapra_voice_for_fr_ar_en(language):
    for product in ("rassed", "dalila", None):
        assert "tapra" not in voice_for(language, load_voices(product=product)).provider_voices


def test_bad_provider_voice_pattern_rejected(tmp_path):
    body = ("voices:\n  aeb:\n    locale: ar-TN\n    voice: ar-TN-ReemNeural\n"
            "    provider_voices: {tapra: Youssef}\n")
    with pytest.raises(ValidationError):
        load_voices(_file(tmp_path, body))


def test_unknown_provider_key_rejected(tmp_path):
    body = ("voices:\n  aeb:\n    locale: ar-TN\n    voice: ar-TN-ReemNeural\n"
            "    provider_voices: {google: youssef}\n")
    with pytest.raises(ValidationError):
        load_voices(_file(tmp_path, body))


def test_dalila_reads_arabic_replies_with_the_tunisian_voice():
    voices = load_voices(product="dalila")
    assert voice_for("ar", voices).voice == "ar-TN-ReemNeural" and voice_for("aeb", voices).voice == "ar-TN-ReemNeural"
    assert voice_for("ar", load_voices()).voice == "ar-SA-ZariyahNeural"
    assert voice_for("ar", load_voices(product="rassed")).voice == "ar-SA-ZariyahNeural"
