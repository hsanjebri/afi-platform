import json

import pytest
from pydantic import SecretStr

from kernel.config import InferenceSettings, Settings
from modules.inference import runtime as rtmod
from modules.inference.adapters.anthropic import AnthropicAdapter
from modules.inference.adapters.azure_speech import AzureSpeechAdapter
from modules.inference.adapters.cohere_speech import CohereTranscribeAdapter
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.adapters.openai import OpenAIAdapter
from modules.inference.adapters.tapra_speech import TapraSpeechAdapter
from modules.inference.cache import NullCache
from modules.inference.meter import AsyncMeter, NullMeter
from modules.inference.protection import ContractGuards, GuardRunner
from modules.inference.runtime import build_runtime, describe, runtime, shutdown, use_runtime
from modules.inference.tests.guards_double import MemoryGuards
from modules.inference.tests.netaudit import NetworkAudit

FAKE_KEY = "fake-key-not-real-1234"
FAKE_URL = "https://provider.invalid-test-host.example:8443"


def settings(**kw) -> Settings:
    kw.setdefault("cache_enabled", False)
    kw.setdefault("meter", "memory")
    return Settings(_env_file=None, inference=InferenceSettings(_env_file=None, **kw))


@pytest.fixture(autouse=True)
def isolated_default(monkeypatch):
    # These tests supply their own provider configuration; a developer's shell must not supply the rest.
    for name in (
        "LUNAROUTE_BASE_URL", "LUNAROUTE_API_KEY", "OLLAMA_BASE_URL",
        "ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "OPENAI_BASE_URL", "OPENAI_API_KEY",
        "INFERENCE_AZURE_SPEECH_REGION", "AZURE_SPEECH_REGION", "INFERENCE_AZURE_SPEECH_KEY",
        "AZURE_SPEECH_KEY", "INFERENCE_COHERE_API_KEY", "COHERE_API_KEY",
        "INFERENCE_TAPRA_API_KEY", "TAPRA_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    rtmod.reset_runtime()
    yield
    rtmod.reset_runtime()


def test_runtime_build_does_no_io():
    with NetworkAudit() as audit:
        rt = build_runtime(settings(lunaroute_base_url=FAKE_URL, lunaroute_api_key=FAKE_KEY,
                                    ollama_base_url="http://127.0.0.1:1",
                                    anthropic_base_url=FAKE_URL, anthropic_api_key=FAKE_KEY,
                                    openai_base_url=FAKE_URL, openai_api_key=FAKE_KEY))
        describe(rt)
    audit.assert_no_network()
    assert isinstance(rt.adapters["anthropic"], AnthropicAdapter) and isinstance(rt.adapters["openai"], OpenAIAdapter)
    shutdown(rt)


def test_default_runtime_with_redis_and_sql_builds_without_io(monkeypatch):
    s = Settings(_env_file=None, inference=InferenceSettings(_env_file=None))  # cache on, meter sql
    monkeypatch.setattr(rtmod, "get_settings", lambda: s)
    with NetworkAudit() as audit:
        first = runtime()
        assert runtime() is first  # built once
        describe(first)
    audit.assert_no_network()


def test_azure_configured_needs_region_and_key():
    def azure(**kw):
        return describe(build_runtime(settings(**kw)))["providers_configured"]["azure"]

    assert azure() is False
    assert azure(azure_speech_region="westeurope") is False
    assert azure(azure_speech_key=FAKE_KEY) is False
    assert azure(azure_speech_region="westeurope", azure_speech_key=FAKE_KEY) is True
    rt = build_runtime(settings(azure_speech_region="westeurope", azure_speech_key=FAKE_KEY))
    assert isinstance(rt.adapters["azure"], AzureSpeechAdapter)
    assert FAKE_KEY not in json.dumps(describe(rt))


def test_cohere_configured_needs_key_and_never_shows_it():
    def cohere(**kw):
        return describe(build_runtime(settings(**kw)))["providers_configured"]["cohere"]

    assert cohere() is False
    assert cohere(cohere_api_key="   ") is False
    assert cohere(cohere_api_key=FAKE_KEY) is True
    rt = build_runtime(settings(cohere_api_key=FAKE_KEY))
    assert isinstance(rt.adapters["cohere"], CohereTranscribeAdapter)
    assert FAKE_KEY not in json.dumps(describe(rt)) and FAKE_KEY not in repr(rt.adapters["cohere"])
    shutdown(rt)


def test_adapters_follow_settings():
    plain = build_runtime(settings())
    assert set(plain.adapters) == {"lunaroute", "ollama", "anthropic", "openai", "azure", "cohere", "tapra"}  # no fake
    with_fake = build_runtime(settings(allow_fake=True))
    assert isinstance(with_fake.adapters["fake"], FakeAdapter)
    keyed = build_runtime(settings(lunaroute_base_url=FAKE_URL, lunaroute_api_key=FAKE_KEY))
    assert describe(plain)["providers_configured"] == {
        "lunaroute": False, "ollama": False, "anthropic": False, "openai": False, "azure": False,
        "cohere": False, "tapra": False, "fake": False}
    assert describe(with_fake)["providers_configured"]["fake"] is True
    assert describe(keyed)["providers_configured"]["lunaroute"] is True
    no_key = build_runtime(settings(lunaroute_base_url=FAKE_URL))  # URL without key: loads, not configured
    assert describe(no_key)["providers_configured"]["lunaroute"] is False
    for rt in (plain, with_fake, keyed, no_key):
        shutdown(rt)


def test_health_reports_anthropic_and_openai_unconfigured_without_key():
    def configured(**kw):
        return describe(build_runtime(settings(**kw)))["providers_configured"]

    assert isinstance(build_runtime(settings()).adapters["anthropic"], AnthropicAdapter)
    assert isinstance(build_runtime(settings()).adapters["openai"], OpenAIAdapter)
    assert configured() == configured() and configured()["anthropic"] is False and configured()["openai"] is False
    # a URL alone, a key alone and a blank key are not "configured"
    assert configured(anthropic_base_url=FAKE_URL)["anthropic"] is False
    assert configured(anthropic_api_key=FAKE_KEY)["anthropic"] is False
    assert configured(anthropic_base_url=FAKE_URL, anthropic_api_key="   ")["anthropic"] is False
    assert configured(openai_base_url=FAKE_URL)["openai"] is False
    assert configured(openai_api_key=FAKE_KEY)["openai"] is False
    assert configured(openai_base_url=FAKE_URL, openai_api_key="   ")["openai"] is False
    both = configured(anthropic_base_url=FAKE_URL, anthropic_api_key=FAKE_KEY,
                      openai_base_url=FAKE_URL, openai_api_key=FAKE_KEY)
    assert both["anthropic"] is True and both["openai"] is True
    only_anthropic = configured(anthropic_base_url=FAKE_URL, anthropic_api_key=FAKE_KEY)
    assert only_anthropic["anthropic"] is True and only_anthropic["openai"] is False
    rt = build_runtime(settings(anthropic_base_url=FAKE_URL, anthropic_api_key=FAKE_KEY,
                                openai_base_url=FAKE_URL, openai_api_key=FAKE_KEY))
    dumped = json.dumps(describe(rt)) + repr(rt.adapters["anthropic"]) + repr(rt.adapters["openai"])
    assert FAKE_KEY not in dumped and "invalid-test-host" not in dumped
    shutdown(rt)


def test_cache_and_meter_follow_settings():
    rt = build_runtime(settings(meter="off"))
    assert isinstance(rt.cache, NullCache) and isinstance(rt.meter, NullMeter)
    rt2 = build_runtime(settings())
    assert isinstance(rt2.meter, AsyncMeter)
    shutdown(rt)
    shutdown(rt2)


def test_use_runtime_restores_previous():
    a, b = build_runtime(settings()), build_runtime(settings())
    with use_runtime(a):
        assert runtime() is a
        with use_runtime(b):
            assert runtime() is b
        assert runtime() is a
    assert runtime() is not a and runtime() is not b
    shutdown(a)
    shutdown(b)


def test_shutdown_stops_the_meter_writer_thread():
    import threading
    from modules.inference.meter import MeterRow
    from modules.inference.cache import BoundedCache, MemoryCache
    rt = build_runtime(settings(), cache=BoundedCache(MemoryCache(), breaker_s=1.0))
    rt.cache.set("k", "v", 5, limit_s=1.0)
    cache_thread = rt.cache._thread
    assert cache_thread is not None and cache_thread.is_alive()
    rt.meter.record(MeterRow(trace_id="t", task="t", operation="generate", priority="live",
                             data_level="public", outcome="ok"))
    assert any(t.name == "inference-meter-writer" for t in threading.enumerate())
    shutdown(rt)
    cache_thread.join(1)
    assert not cache_thread.is_alive()
    assert not any(t.name == "inference-meter-writer" and t.is_alive() for t in threading.enumerate())
    shutdown(rt)  # twice is harmless


def test_describe_never_contains_url_or_key():
    rt = build_runtime(settings(lunaroute_base_url=FAKE_URL, lunaroute_api_key=SecretStr(FAKE_KEY),
                                ollama_base_url="http://127.0.0.1:1", local_hosts="models.internal.test",
                                anthropic_base_url=FAKE_URL, anthropic_api_key=SecretStr(FAKE_KEY),
                                openai_base_url=FAKE_URL, openai_api_key=SecretStr(FAKE_KEY)))
    text = json.dumps(describe(rt))
    for secret in (FAKE_KEY, "invalid-test-host", "127.0.0.1", "models.internal.test", "8443"):
        assert secret not in text
    info = describe(rt)
    assert info["not_built"] == []
    # describe() exposes only a count of tasks, so the ids come from the registry the runtime was built with
    assert info["tasks"] >= 5 and info["models"] == 15
    task_ids = {t.task for t in rt.registry.list_tasks()}
    assert {"proc.legal_qa", "proc.summarise", "dalila.route", "proc.embed", "retrieval.embed"} <= task_ids
    assert info["local_destinations"] == {"ollama": True}
    shutdown(rt)


def test_build_runtime_defaults_to_contract_guards_without_io():
    with NetworkAudit() as audit:
        rt = build_runtime(settings(guards_workers=3, guards_timeout_s=1.5, guards_breaker_s=7.0))
    audit.assert_no_network()
    assert isinstance(rt.guards, ContractGuards)
    assert isinstance(rt.guard_runner, GuardRunner)
    stats = rt.guard_runner.stats()
    assert stats["workers"] == 3 and stats["idle"] == 3
    assert isinstance(rt.scan_runner, GuardRunner) and rt.scan_runner is not rt.guard_runner
    assert rt.scan_runner.stats()["workers"] == 3
    double = MemoryGuards()
    other = build_runtime(settings(), guards=double)
    assert other.guards is double
    shutdown(rt)
    shutdown(other)


def test_describe_reports_guards_stats_without_text():
    rt = build_runtime(settings(guards_workers=2), guards=MemoryGuards())
    info = describe(rt)
    assert set(info["guards"]) == {"workers", "idle", "breaker_open", "completed", "timeouts", "busy",
                                   "breaker_rejected", "refused"}
    assert info["guards"]["workers"] == 2 and info["guards"]["breaker_open"] is False
    assert set(info["guards_scan"]) == set(info["guards"]) and info["guards_scan"]["workers"] == 2
    assert all(isinstance(v, (int, bool)) for v in info["guards"].values())
    rt.guard_runner.run(lambda: "marker-value-not-real", call_deadline=rt.clock() + 5)
    after = describe(rt)
    assert after["guards"]["completed"] == 1
    assert "marker-value-not-real" not in json.dumps(after)
    shutdown(rt)


def test_shutdown_closes_the_guards_runner():
    import threading
    before = set(threading.enumerate())
    rt = build_runtime(settings(guards_workers=2))
    mine = [t for t in threading.enumerate() if t not in before and t.name.startswith("inference-guards-")]
    assert len(mine) == 4 and all(t.is_alive() for t in mine)  # two lanes of two workers
    shutdown(rt)
    for t in mine:
        t.join(2)
    assert not any(t.is_alive() for t in mine)
    from modules.inference.adapters.base import ProviderError
    with pytest.raises(ProviderError) as err:
        rt.guard_runner.run(lambda: 1, call_deadline=rt.clock() + 5)
    assert err.value.kind == "guard_unavailable"  # a closed runner refuses at once
    with pytest.raises(ProviderError) as err:
        rt.scan_runner.run(lambda: 1, call_deadline=rt.clock() + 5)
    assert err.value.kind == "guard_unavailable"
    shutdown(rt)  # twice is harmless


# -- Tapra (#197) --------------------------------------------------------------------------------


def test_health_reports_tapra_unconfigured_without_key():
    rt = build_runtime(settings())
    try:
        assert isinstance(rt.adapters["tapra"], TapraSpeechAdapter)
        assert describe(rt)["providers_configured"]["tapra"] is False
    finally:
        shutdown(rt)
    keyed = build_runtime(settings(tapra_api_key=FAKE_KEY))
    try:
        assert describe(keyed)["providers_configured"]["tapra"] is True
    finally:
        shutdown(keyed)


def test_health_never_shows_tapra_key():
    rt = build_runtime(settings(tapra_api_key=FAKE_KEY))
    try:
        blob = json.dumps(describe(rt))
    finally:
        shutdown(rt)
    assert FAKE_KEY not in blob and FAKE_KEY not in repr(rt.adapters["tapra"])
