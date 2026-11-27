"""The pipeline with a real Redis cache: a refused call touches nothing, a screened text is never stored.
Keys live under a unique prefix and are deleted one by one. Fake markers only."""
from __future__ import annotations

import threading
import uuid

import pytest
import redis

from kernel.config import get_settings
from kernel.testing import redis_available
from modules.inference.cache import BoundedCache, RedisCache
from modules.inference.contract import GenerateRequest, PolicyBlocked, generate
from modules.inference.runtime import shutdown, use_runtime
from modules.inference.tests.fake_http_server import FakeHTTPServer
from modules.inference.tests.helpers import write_registry
from modules.inference.tests.netaudit import NetworkAudit
from modules.inference.tests.openai_fixtures import build_runtime, openai_handler, standard_models

pytestmark = [
    pytest.mark.redis,
    pytest.mark.skipif(not redis_available(), reason="Redis unreachable"),
]

AMOUNT = "9999 DT"


@pytest.fixture
def prefix():
    return f"afi_test:inference:{uuid.uuid4().hex}:"


@pytest.fixture
def world(tmp_path, prefix):
    """A runtime over a real `RedisCache` (own prefix), a fake lunaroute and a fake ollama."""
    redis_url = get_settings().redis_url
    raw = redis.Redis.from_url(redis_url, decode_responses=True)
    luna = FakeHTTPServer(openai_handler({"*": "ok"}))
    ollama = FakeHTTPServer(openai_handler({"*": "reply:local-reply"}))
    cache = BoundedCache(RedisCache(redis_url, prefix=prefix, socket_timeout_s=1.0), breaker_s=10)

    def task(name, model, fallbacks=()):
        return {"task": name, "operation": "generate", "priority": "live", "model": model,
                "fallbacks": list(fallbacks)}

    tasks = [task("proc.redis_luna", "lunaroute.chat"), task("proc.redis_fallback", "lunaroute.chat", ["ollama.chat"])]
    registry = write_registry(tmp_path, standard_models(), tasks)
    rt = build_runtime(registry, {"lunaroute": luna, "ollama": ollama}, cache=cache)
    keys = lambda: raw.keys(prefix + "*")  # noqa: E731 - only this test's own prefix
    try:
        with use_runtime(rt):
            yield rt, luna, ollama, cache, keys
    finally:
        shutdown(rt)
        luna.stop()
        ollama.stop()
        leftovers = raw.keys(prefix + "*")
        if leftovers:
            raw.delete(*leftovers)
        raw.close()


def _ask(task: str, content: str, level="internal"):
    return generate(GenerateRequest(task=task, messages=[{"role": "user", "content": content, "level": level}]))


def test_scan_refusal_with_redis_does_no_network_io(world):
    _, luna, ollama, cache, keys = world
    with NetworkAudit() as audit:
        with pytest.raises(PolicyBlocked):
            _ask("proc.redis_luna", f"le montant est {AMOUNT}")
        assert audit.events == []  # no resolution and no connect at all, Redis included
    assert luna.requests == [] and ollama.requests == []
    assert keys() == []
    assert (cache.errors, cache.timeouts, cache.bypassed) == (0, 0, 0)  # the cache was never asked


def test_text_raised_by_the_screen_is_not_written_to_redis(world):
    _, luna, ollama, cache, keys = world
    # labelled internal, the screen raises it to confidential: the local fallback serves it
    for _ in range(2):
        assert _ask("proc.redis_fallback", f"le montant est {AMOUNT}").text == "local-reply"
    assert luna.requests == [] and len(ollama.requests) == 2  # served twice: nothing was read back
    assert keys() == []
    assert (cache.errors, cache.timeouts, cache.bypassed) == (0, 0, 0)


def test_clean_call_uses_redis(world):
    _, luna, _, cache, keys = world
    first = _ask("proc.redis_luna", "bonjour", level="public")
    assert len(keys()) == 1
    second = _ask("proc.redis_luna", "bonjour", level="public")
    assert second.text == first.text == "ok-reply"
    assert len(luna.requests) == 1  # the second answer came back from Redis
    assert cache.errors == cache.timeouts == 0
