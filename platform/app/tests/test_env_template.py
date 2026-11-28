"""The settings classes load from an unmodified copy of .env.example: blank voice values mean "not set"."""
import re
import shutil
from pathlib import Path

from kernel.config import InferenceSettings, RassedSettings, Settings
from modules.voice.settings import VoiceSettings

TEMPLATE = Path(__file__).resolve().parents[3] / ".env.example"
VOICE_NAMES = ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "AZURE_SPEECH_REGION", "AZURE_SPEECH_KEY",
               "VOICE_DATA_LEVEL")


def test_template_names_the_voice_variables():
    names = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", TEMPLATE.read_text(encoding="utf-8"), re.MULTILINE))
    assert set(VOICE_NAMES) <= names


def test_settings_load_from_env_example(monkeypatch, tmp_path):
    copy = tmp_path / "template.env"
    shutil.copyfile(TEMPLATE, copy)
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
