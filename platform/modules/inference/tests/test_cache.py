"""Cache rule, keys, backends and the bounded wrapper (no real Redis needed)."""

from __future__ import annotations

import logging
import socket
import threading
import time

import pytest

from kernel.data_levels import DATA_LEVELS
from modules.inference.cache import (
    BoundedCache,
    MemoryCache,
    NullCache,
    RedisCache,
    cache_key,
    cacheable,
)


@pytest.mark.parametrize("level", [*DATA_LEVELS, None])
@pytest.mark.parametrize(
    "operation,temperature,when_allowed",
    [
        ("generate", 0.0, True),
        ("generate", 0.01, False),
        ("generate", None, False),
        ("decide", None, True),
        ("embed", None, True),
        ("stream", 0.0, False),
        ("transcribe", None, False),
        ("speak", None, False),
    ],
)
def test_cacheable_boundaries(level, operation, temperature, when_allowed):
    expected = when_allowed and level in ("public", "internal")
    assert cacheable(operation, level, temperature=temperature) is expected


def test_cacheable_rejects_unknown_level():
    assert cacheable("embed", "secret") is False  # type: ignore[arg-type]


def test_key_has_no_request_text():
    secret = "SECRET-PROMPT-TEXT"
    key = cache_key(operation="generate", fingerprint="fp1", request_json=f'{{"m": "{secret}"}}')
    assert len(key) == 64 and int(key, 16) >= 0
    assert secret not in key and "generate" not in key and "fp1" not in key


def test_key_changes_with_fingerprint():
    a = cache_key(operation="embed", fingerprint="fp1", request_json="{}")
    b = cache_key(operation="embed", fingerprint="fp2", request_json="{}")
    c = cache_key(operation="decide", fingerprint="fp1", request_json="{}")
    assert len({a, b, c}) == 3
    assert a == cache_key(operation="embed", fingerprint="fp1", request_json="{}")
    # field boundaries are unambiguous
    assert cache_key(operation="ab", fingerprint="c", request_json="") != cache_key(
        operation="a", fingerprint="bc", request_json=""
    )


def test_memory_cache_expires():
    now = [100.0]
    cache = MemoryCache(clock=lambda: now[0])
    assert cache.get("k") is None
    cache.set("k", "v", 10)
    assert cache.get("k") == "v"
    now[0] = 109.9
    assert cache.get("k") == "v"
    now[0] = 110.0
    assert cache.get("k") is None
    assert (cache.gets, cache.sets) == (4, 1)


def test_null_cache_is_always_a_miss():
    cache = NullCache()
    cache.set("k", "v", 10)
    assert cache.get("k") is None


class _Inner:
    def __init__(self, *, sleep_s=0.0, error=None):
        self.sleep_s, self.error = sleep_s, error
        self.calls = 0
        self.store: dict[str, str] = {}

    def get(self, key):
        self.calls += 1
        time.sleep(self.sleep_s)
        if self.error:
            raise self.error
        return self.store.get(key)

    def set(self, key, value, ttl_s):
        self.calls += 1
        time.sleep(self.sleep_s)
        if self.error:
            raise self.error
        self.store[key] = value


def test_bounded_cache_round_trip():
    bounded = BoundedCache(_Inner(), breaker_s=10)
    bounded.set("k", "v", 5, limit_s=1)
    assert bounded.get("k", limit_s=1) == "v"
    assert (bounded.timeouts, bounded.errors, bounded.bypassed) == (0, 0, 0)


def test_bounded_cache_close_stops_the_worker_and_is_idempotent():
    bounded = BoundedCache(_Inner(), breaker_s=10)
    bounded.set("k", "v", 5, limit_s=1)
    thread = bounded._thread
    assert thread is not None and thread.is_alive()
    bounded.close()
    bounded.close()
    thread.join(1)
    assert not thread.is_alive()
    assert bounded.get("k", limit_s=1) is None  # closed: bypassed, no error


def test_bounded_cache_blocking_get_returns_miss_within_limit():
    bounded = BoundedCache(_Inner(sleep_s=5), breaker_s=10)
    started = time.monotonic()
    assert bounded.get("k", limit_s=0.2) is None
    assert time.monotonic() - started < 0.3
    assert bounded.timeouts == 1


def test_bounded_cache_opens_breaker_and_bypasses():
    now = [0.0]
    inner = _Inner(sleep_s=0.3)
    bounded = BoundedCache(inner, breaker_s=30, clock=lambda: now[0])
    assert bounded.get("k", limit_s=0.05) is None
    time.sleep(0.4)  # worker free again; only the breaker is left
    inner.sleep_s = 0
    calls = inner.calls
    assert bounded.get("k", limit_s=1) is None
    bounded.set("k", "v", 5, limit_s=1)
    assert inner.calls == calls and bounded.bypassed == 2
    now[0] = 31.0
    bounded.set("k", "v", 5, limit_s=1)
    assert bounded.get("k", limit_s=1) == "v"


def test_bounded_cache_busy_worker_bypasses():
    inner = _Inner(sleep_s=0.5)
    bounded = BoundedCache(inner, breaker_s=0)  # breaker never holds: only busy can bypass
    assert bounded.get("k", limit_s=0.05) is None
    calls = inner.calls
    assert bounded.get("k", limit_s=0.05) is None
    assert inner.calls == calls and bounded.bypassed == 1
    time.sleep(0.6)
    inner.sleep_s = 0
    bounded.set("k", "v", 5, limit_s=1)
    assert bounded.get("k", limit_s=1) == "v"


def test_bounded_cache_error_is_a_miss_logged_by_class_name(caplog):
    inner = _Inner(error=ConnectionError("host=secret-host payload=SECRET"))
    bounded = BoundedCache(inner, breaker_s=10)
    with caplog.at_level(logging.WARNING, logger="afi.inference"):
        assert bounded.get("k", limit_s=1) is None
        bounded.set("k", "v", 5, limit_s=1)  # breaker open: bypassed, no second log
    assert bounded.errors == 1 and bounded.bypassed == 1
    messages = [r.getMessage() for r in caplog.records]
    assert messages == ["inference cache bypassed: ConnectionError"]
    assert "SECRET" not in caplog.text


def test_bounded_cache_timeout_is_logged_as_timeout(caplog):
    bounded = BoundedCache(_Inner(sleep_s=0.5), breaker_s=10)
    with caplog.at_level(logging.WARNING, logger="afi.inference"):
        bounded.get("k", limit_s=0.05)
    assert [r.getMessage() for r in caplog.records] == ["inference cache bypassed: timeout"]


def test_bounded_cache_zero_limit_bypasses_without_calling_inner():
    inner = _Inner()
    bounded = BoundedCache(inner, breaker_s=10)
    assert bounded.get("k", limit_s=0) is None
    assert inner.calls == 0 and bounded.bypassed == 1


def test_slow_redis_name_resolution_is_bounded(monkeypatch):
    def slow(*args, **kwargs):
        time.sleep(2)
        raise socket.gaierror("slow test resolver")

    monkeypatch.setattr(socket, "getaddrinfo", slow)
    bounded = BoundedCache(RedisCache("redis://slow.test:6379/0"), breaker_s=10)
    started = time.monotonic()
    assert bounded.get("k", limit_s=0.2) is None
    assert time.monotonic() - started < 0.5


def test_trickling_redis_reply_is_bounded():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    stop = threading.Event()

    def serve():
        server.settimeout(0.1)
        conn = None
        while not stop.is_set() and conn is None:
            try:
                conn, _ = server.accept()
            except OSError:
                continue
        if conn is None:
            return
        try:
            conn.settimeout(1)
            conn.recv(4096)
            for byte in b"$5\r\nhello\r\n" * 40:
                if stop.is_set():
                    break
                conn.sendall(bytes([byte]))
                time.sleep(0.05)
        except OSError:
            pass
        finally:
            conn.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        port = server.getsockname()[1]
        bounded = BoundedCache(RedisCache(f"redis://127.0.0.1:{port}/0", socket_timeout_s=5), breaker_s=10)
        started = time.monotonic()
        assert bounded.get("k", limit_s=0.2) is None
        assert time.monotonic() - started < 0.5
        assert bounded.timeouts == 1
    finally:
        stop.set()
        thread.join(2)
        server.close()
