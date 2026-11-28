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
        "fr": VoiceChoice(locale="fr-FR", voice="fr-FR-DeniseNeural"),
        "ar": VoiceChoice(locale="ar-SA", voice="ar-SA-ZariyahNeural"),
        "aeb": VoiceChoice(locale="ar-TN", voice="ar-TN-ReemNeural"),
        "en": VoiceChoice(locale="en-US", voice="en-US-JennyNeural"),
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
