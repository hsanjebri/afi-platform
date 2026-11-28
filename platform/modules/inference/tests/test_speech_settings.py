import pytest
from pydantic import ValidationError

from kernel.config import InferenceSettings, Settings

NAMES = ("INFERENCE_AZURE_SPEECH_REGION", "AZURE_SPEECH_REGION", "INFERENCE_AZURE_SPEECH_KEY", "AZURE_SPEECH_KEY")
FAKE_KEY = "azure-fake-key-not-real-1234"


@pytest.fixture
def env(monkeypatch):
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(InferenceSettings.model_config, "env_file", None)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    return monkeypatch


def load() -> InferenceSettings:
    return Settings(_env_file=None).inference


def test_azure_settings_default_none(env):
    s = load()
    assert s.azure_speech_region is None
    assert s.azure_speech_key is None


@pytest.mark.parametrize("blank", ["", "   "])
@pytest.mark.parametrize("prefix", ["INFERENCE_", ""])
def test_blank_azure_values_are_unset(env, blank, prefix):
    env.setenv(f"{prefix}AZURE_SPEECH_REGION", blank)
    env.setenv(f"{prefix}AZURE_SPEECH_KEY", blank)
    s = load()
    assert s.azure_speech_region is None
    assert s.azure_speech_key is None


@pytest.mark.parametrize("region,ok", [
    ("ab", True), ("a" * 32, True), ("westeurope", True), ("uk2", True),
    ("a", False), ("a" * 33, False), ("West", False), ("west-europe", False), ("west.eu", False),
    ("west europe", False),
])
def test_azure_region_pattern_boundaries(env, region, ok):
    env.setenv("AZURE_SPEECH_REGION", region)
    if ok:
        assert load().azure_speech_region == region
    else:
        with pytest.raises(ValidationError):
            load()


def test_azure_key_is_secret(env):
    env.setenv("AZURE_SPEECH_KEY", FAKE_KEY)
    s = load()
    assert s.azure_speech_key is not None
    assert s.azure_speech_key.get_secret_value() == FAKE_KEY
    top = Settings(_env_file=None)
    for text in (repr(s), str(s), repr(top), repr(s.model_dump()), s.model_dump_json(), top.model_dump_json()):
        assert FAKE_KEY not in text


def test_unprefixed_env_aliases(env):
    env.setenv("AZURE_SPEECH_REGION", "westeurope")
    env.setenv("AZURE_SPEECH_KEY", FAKE_KEY)
    s = load()
    assert s.azure_speech_region == "westeurope"
    assert s.azure_speech_key.get_secret_value() == FAKE_KEY
    env.setenv("INFERENCE_AZURE_SPEECH_REGION", "francecentral")
    assert load().azure_speech_region == "francecentral"


# -- Tapra (#197) --------------------------------------------------------------------------------

TAPRA_NAMES = ("INFERENCE_TAPRA_API_KEY", "TAPRA_API_KEY", "tapra_api_key")


@pytest.fixture
def tapra_env(env):
    for name in TAPRA_NAMES:
        env.delenv(name, raising=False)
    return env


def test_tapra_key_defaults_to_none(tapra_env):
    assert load().tapra_api_key is None


@pytest.mark.parametrize("blank", ["", "   "])
@pytest.mark.parametrize("prefix", ["INFERENCE_", ""])
def test_blank_tapra_key_is_none(tapra_env, blank, prefix):
    tapra_env.setenv(f"{prefix}TAPRA_API_KEY", blank)
    assert load().tapra_api_key is None


def test_tapra_key_alias_read(tapra_env):
    tapra_env.setenv("TAPRA_API_KEY", FAKE_KEY)
    assert load().tapra_api_key.get_secret_value() == FAKE_KEY
    tapra_env.setenv("INFERENCE_TAPRA_API_KEY", FAKE_KEY + "-2")
    assert load().tapra_api_key.get_secret_value() == FAKE_KEY + "-2"


def test_tapra_key_is_secret(tapra_env):
    tapra_env.setenv("TAPRA_API_KEY", FAKE_KEY)
    s = load()
    top = Settings(_env_file=None)
    for text in (repr(s), str(s), repr(top), repr(s.model_dump()), s.model_dump_json(), top.model_dump_json()):
        assert FAKE_KEY not in text
