import json

import pytest
from pydantic import SecretStr

from kernel.config import InferenceSettings, Settings
from modules.inference import runtime as rtmod
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.cache import NullCache
from modules.inference.meter import AsyncMeter, NullMeter
from modules.inference.runtime import build_runtime, describe, runtime, shutdown, use_runtime
from modules.inference.tests.netaudit import NetworkAudit

FAKE_KEY = "fake-key-not-real-1234"
FAKE_URL = "https://provider.invalid-test-host.example:8443"


def settings(**kw) -> Settings:
    kw.setdefault("cache_enabled", False)
    kw.setdefault("meter", "memory")
    return Settings(_env_file=None, inference=InferenceSettings(_env_file=None, **kw))


@pytest.fixture(autouse=True)
def isolated_default():
    rtmod.reset_runtime()
    yield
    rtmod.reset_runtime()


def test_runtime_build_does_no_io():
    with NetworkAudit() as audit:
        rt = build_runtime(settings(lunaroute_base_url=FAKE_URL, lunaroute_api_key=FAKE_KEY,
                                    ollama_base_url="http://127.0.0.1:1"))
        describe(rt)
    audit.assert_no_network()
    shutdown(rt)


def test_default_runtime_with_redis_and_sql_builds_without_io(monkeypatch):
    s = Settings(_env_file=None, inference=InferenceSettings(_env_file=None))  # cache on, meter sql
    monkeypatch.setattr(rtmod, "get_settings", lambda: s)
    with NetworkAudit() as audit:
        first = runtime()
        assert runtime() is first  # built once
        describe(first)
    audit.assert_no_network()


def test_adapters_follow_settings():
    plain = build_runtime(settings())
    assert set(plain.adapters) == {"lunaroute", "ollama"}  # no fake without allow_fake
    with_fake = build_runtime(settings(allow_fake=True))
    assert isinstance(with_fake.adapters["fake"], FakeAdapter)
    keyed = build_runtime(settings(lunaroute_base_url=FAKE_URL, lunaroute_api_key=FAKE_KEY))
    assert describe(plain)["providers_configured"] == {"lunaroute": False, "ollama": False, "fake": False}
    assert describe(with_fake)["providers_configured"]["fake"] is True
    assert describe(keyed)["providers_configured"]["lunaroute"] is True
    no_key = build_runtime(settings(lunaroute_base_url=FAKE_URL))  # URL without key: loads, not configured
    assert describe(no_key)["providers_configured"]["lunaroute"] is False
    for rt in (plain, with_fake, keyed, no_key):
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
                                ollama_base_url="http://127.0.0.1:1", local_hosts="models.internal.test"))
    text = json.dumps(describe(rt))
    for secret in (FAKE_KEY, "invalid-test-host", "127.0.0.1", "models.internal.test", "8443"):
        assert secret not in text
    info = describe(rt)
    assert info["not_built"] == ["transcribe", "speak"]
    # describe() exposes only a count of tasks, so the ids come from the registry the runtime was built with
    assert info["tasks"] >= 5 and info["models"] == 4
    task_ids = {t.task for t in rt.registry.list_tasks()}
    assert {"proc.legal_qa", "proc.summarise", "dalila.route", "proc.embed", "retrieval.embed"} <= task_ids
    assert info["local_destinations"] == {"ollama": True}
    shutdown(rt)
