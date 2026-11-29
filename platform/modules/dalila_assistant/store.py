"""dalila_assistant stores: a key-value store with idle expiry, in memory (tests) or in Redis (production).

The stored value is the JSON of an `AssistantState`: codes only. An entry is gone when the clock reaches its
expiry; every put restarts the count.
"""
import threading
import time
from collections.abc import Callable
from typing import Protocol

import redis

PREFIX = "afi:dalila_assistant:v1:"


class AssistantStore(Protocol):
    def get(self, key: str) -> str | None: ...

    def put(self, key: str, value: str, ttl_s: int) -> None: ...

    def delete(self, key: str) -> None: ...


class MemoryAssistantStore:
    """An entry is gone when the clock reaches its expiry; every put restarts the count."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._entries: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> str | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            value, expires_at = entry
            if self._clock() >= expires_at:
                del self._entries[key]
                return None
            return value

    def put(self, key: str, value: str, ttl_s: int) -> None:
        with self._lock:
            self._entries[key] = (value, self._clock() + ttl_s)

    def delete(self, key: str) -> None:
        with self._lock:
            self._entries.pop(key, None)


class RedisAssistantStore:
    """`SET EX` under `prefix` (the production prefix by default; tests pass a unique one)."""

    def __init__(self, url: str, *, timeout_s: float, prefix: str = PREFIX) -> None:
        self._prefix = prefix
        self._client = redis.Redis.from_url(url, decode_responses=True, socket_timeout=timeout_s,
                                            socket_connect_timeout=timeout_s)

    def get(self, key: str) -> str | None:
        return self._client.get(self._prefix + key)

    def put(self, key: str, value: str, ttl_s: int) -> None:
        self._client.set(self._prefix + key, value, ex=ttl_s)

    def delete(self, key: str) -> None:
        self._client.delete(self._prefix + key)
