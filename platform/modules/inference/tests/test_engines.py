"""`list_engines`: which model serves each task and whether its provider is configured; never a key or a URL."""
import json
import os

import pytest

from kernel.config import InferenceSettings, Settings
from modules.inference import runtime as rtmod
from modules.inference.contract import EngineStatus, list_engines
from modules.inference.runtime import build_runtime, shutdown, use_runtime

FAKE_KEY = "fake-key-not-real-1234"
FAKE_URL = "https://provider.invalid-test-host.example:8443/v1"


def settings(**kw) -> Settings:
    kw.setdefault("cache_enabled", False)
    kw.setdefault("meter", "memory")
    return Settings(_env_file=None, inference=InferenceSettings(_env_file=None, **kw))


PROVIDER_ENV = ("LUNAROUTE", "OLLAMA", "ANTHROPIC", "OPENAI", "COHERE", "TAPRA", "AZURE_SPEECH")


@pytest.fixture(autouse=True)
def isolated_default(monkeypatch):
    for name in list(os.environ):  # a developer's real keys must not decide what these tests see
        if name.startswith(PROVIDER_ENV):
            monkeypatch.delenv(name)
    rtmod.reset_runtime()
    yield
    rtmod.reset_runtime()


def engines(**kw) -> list[EngineStatus]:
    rt = build_runtime(settings(**kw))
    try:
        with use_runtime(rt):
            return list_engines()
    finally:
        shutdown(rt)


def test_every_task_is_listed_with_its_provider():
    found = engines()
    assert found and all(isinstance(e, EngineStatus) for e in found)
    assert len({e.task for e in found}) == len(found)
    assert {"lunaroute", "ollama"} <= {e.provider for e in found}


def test_configured_follows_the_settings_and_flips_with_the_key():
    def lunaroute(**kw) -> set[bool]:
        return {e.configured for e in engines(**kw) if e.provider == "lunaroute"}

    assert lunaroute() == {False}
    assert lunaroute(lunaroute_base_url=FAKE_URL) == {False}               # a URL alone is not enough
    assert lunaroute(lunaroute_api_key=FAKE_KEY) == {False}                # nor a key alone
    assert lunaroute(lunaroute_base_url=FAKE_URL, lunaroute_api_key=FAKE_KEY) == {True}
    assert lunaroute(lunaroute_base_url=FAKE_URL, lunaroute_api_key="   ") == {False}   # blank key


def test_no_secret_or_url_appears_even_when_every_key_is_set():
    found = engines(lunaroute_base_url=FAKE_URL, lunaroute_api_key=FAKE_KEY, anthropic_base_url=FAKE_URL,
                    anthropic_api_key=FAKE_KEY, openai_base_url=FAKE_URL, openai_api_key=FAKE_KEY,
                    cohere_api_key=FAKE_KEY, tapra_api_key=FAKE_KEY, azure_speech_key=FAKE_KEY,
                    azure_speech_region="westeurope", ollama_base_url="http://127.0.0.1:1")
    dump = json.dumps([e.model_dump() for e in found])
    assert FAKE_KEY not in dump and "invalid-test-host" not in dump
    assert set(EngineStatus.model_fields) == {"task", "operation", "model", "provider", "configured", "local_only"}
