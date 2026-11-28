"""The settings classes load from .env.example (or, where the file is absent, the same voice names left empty): blank means "not set"."""
import re
import shutil
from pathlib import Path

from kernel.config import InferenceSettings, RassedSettings, Settings
from modules.voice.settings import VoiceSettings

TEMPLATE = Path(__file__).resolve().parents[3] / ".env.example"
VOICE_NAMES = ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "AZURE_SPEECH_REGION", "AZURE_SPEECH_KEY",
               "VOICE_DATA_LEVEL", "VOICE_CONSENT_TIMEOUT_S")


def _env_file(tmp_path: Path) -> Path:
    """A copy of the real template, or, where the repository file is absent (the image ships platform/ only), the voice names left empty."""
    copy = tmp_path / "template.env"
    if TEMPLATE.is_file():
        shutil.copyfile(TEMPLATE, copy)
    else:
        copy.write_text("".join(f"{name}=\n" for name in VOICE_NAMES), encoding="utf-8")
    return copy


def test_template_names_the_voice_variables_empty(tmp_path):
    text = _env_file(tmp_path).read_text(encoding="utf-8")
    for name in VOICE_NAMES:
        assert re.search(rf"^{name}=[ \t]*$", text, re.MULTILINE), f"{name} must be present with an empty value"


def test_settings_load_from_env_example(monkeypatch, tmp_path):
    copy = _env_file(tmp_path)
    for name in re.findall(r"^#?\s*([A-Z][A-Z0-9_]*)=", copy.read_text(encoding="utf-8"), re.MULTILINE):
        monkeypatch.delenv(name, raising=False)
    for name in ("INFERENCE_AZURE_SPEECH_REGION", "INFERENCE_AZURE_SPEECH_KEY", "VOICE_LIVEKIT_URL",
                 "VOICE_LIVEKIT_API_KEY", "VOICE_LIVEKIT_API_SECRET"):
        monkeypatch.delenv(name, raising=False)

    Settings(_env_file=copy)
    RassedSettings(_env_file=copy)
    inference = InferenceSettings(_env_file=copy)
    voice = VoiceSettings(_env_file=copy)

    assert inference.azure_speech_region is None and inference.azure_speech_key is None
    assert voice.data_level is None
    assert voice.livekit_url is None and voice.livekit_api_key is None and voice.livekit_api_secret is None
    assert voice.consent_timeout_s == VoiceSettings.model_fields["consent_timeout_s"].default
