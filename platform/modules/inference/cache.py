"""Cache for the inference service: the cacheability rule, hashed keys, backends, and the bounded wrapper.

Only `public` and `internal` calls are ever cached; a confidential, personal or unlabelled call
never reaches a cache object. Keys are sha256 hashes and carry no request text. Every read and
write the service makes goes through `BoundedCache`, which enforces a wall-clock limit itself
(socket timeouts of the Redis client cover neither name resolution nor a trickling reply).
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections.abc import Callable
from typing import Protocol

from kernel.data_levels import DataLevel

log = logging.getLogger("afi.inference.cache")

_CACHEABLE_LEVELS = frozenset({"public", "internal"})


def cacheable(operation: str, level: DataLevel | None, *, temperature: float | None = None) -> bool:
    """The single rule: level public or internal (unlabelled is confidential), and
    `generate` only at temperature 0, `decide` and `embed` always, `read_image` only at `public`, never `stream`."""
    if level not in _CACHEABLE_LEVELS:
        return False
    if operation == "read_image":
        return level == "public"
    if operation == "generate":
        return temperature is not None and temperature == 0
    return operation in ("decide", "embed")


def cache_key(*, operation: str, fingerprint: str, request_json: str) -> str:
    """sha256 hex over operation, registry fingerprint and the request; the key holds no text."""
    digest = hashlib.sha256()
    for part in (operation, fingerprint, request_json):
        raw = part.encode("utf-8")
        digest.update(len(raw).to_bytes(8, "big"))
        digest.update(raw)
    return digest.hexdigest()


class Cache(Protocol):
    def get(self, key: str) -> str | None: ...

    def set(self, key: str, value: str, ttl_s: int) -> None: ...


class NullCache:
    def get(self, key: str) -> str | None:
        return None

    def set(self, key: str, value: str, ttl_s: int) -> None:
        return None


class MemoryCache:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._data: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()
        self.gets = 0
        self.sets = 0

    def get(self, key: str) -> str | None:
        with self._lock:
            self.gets += 1
            item = self._data.get(key)
            if item is None:
                return None
            value, expires = item
            if self._clock() >= expires:
                del self._data[key]
                return None
            return value

    def set(self, key: str, value: str, ttl_s: int) -> None:
        with self._lock:
            self.sets += 1
            self._data[key] = (value, self._clock() + ttl_s)


class RedisCache:
    """Redis backend. Raises on any Redis error: the bounded wrapper decides what a failure means."""

    def __init__(self, url: str, *, prefix: str = "afi:inference:v1:", socket_timeout_s: float = 0.2) -> None:
        import redis

        self._prefix = prefix
        self._client = redis.Redis.from_url(
            url,
            decode_responses=True,
            socket_timeout=socket_timeout_s,
            socket_connect_timeout=socket_timeout_s,
        )

    def get(self, key: str) -> str | None:
        return self._client.get(self._prefix + key)

    def set(self, key: str, value: str, ttl_s: int) -> None:
        self._client.set(self._prefix + key, value, ex=max(1, int(ttl_s)))


class BoundedCache:
    """Runs every inner operation on one daemon worker thread and waits at most `limit_s`.

    A timeout or an exception is a miss (or a skipped write), opens the breaker for `breaker_s`
    and logs once at WARNING. While the breaker is open, or the worker is still busy with an
    earlier operation, the inner cache is not called at all.
    """

    def __init__(self, inner: Cache, *, breaker_s: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._inner = inner
        self._breaker_s = breaker_s
        self._clock = clock
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._job: tuple[Callable[[], object], dict] | None = None
        self._busy = False
        self._closed = False
        self._thread: threading.Thread | None = None
        self._open_until = 0.0
        self.timeouts = 0
        self.errors = 0
        self.bypassed = 0

    def get(self, key: str, *, limit_s: float) -> str | None:
        found, value = self._run(lambda: self._inner.get(key), limit_s)
        return value if found else None  # type: ignore[return-value]

    def set(self, key: str, value: str, ttl_s: int, *, limit_s: float) -> None:
        self._run(lambda: self._inner.set(key, value, ttl_s), limit_s)

    def close(self) -> None:
        """Stop the worker thread; later operations are bypassed. Idempotent, never raises."""
        try:
            with self._cond:
                self._closed = True
                self._cond.notify_all()
            thread = self._thread
            if thread is not None and thread is not threading.current_thread():
                thread.join(0.2)
        except Exception:  # noqa: BLE001
            pass

    def _worker(self) -> None:
        while True:
            with self._cond:
                while self._job is None:
                    if self._closed:
                        return
                    self._cond.wait()
                fn, box = self._job
                self._job = None
            try:
                box["value"] = fn()
            except BaseException as exc:  # noqa: BLE001 - reported to the waiting caller
                box["error"] = exc
            finally:
                with self._cond:
                    self._busy = False
                box["done"].set()

    def _run(self, fn: Callable[[], object], limit_s: float) -> tuple[bool, object]:
        with self._cond:
            if self._closed or self._clock() < self._open_until or self._busy or limit_s <= 0:
                self.bypassed += 1
                return False, None
            self._busy = True
            box: dict = {"done": threading.Event()}
            self._job = (fn, box)
            if self._thread is None:
                self._thread = threading.Thread(target=self._worker, name="inference-cache", daemon=True)
                self._thread.start()
            self._cond.notify()
        if not box["done"].wait(limit_s):
            self._trip("timeout", timeout=True)
            return False, None
        if "error" in box:
            self._trip(type(box["error"]).__name__, timeout=False)
            return False, None
        return True, box.get("value")

    def _trip(self, reason: str, *, timeout: bool) -> None:
        with self._lock:
            if timeout:
                self.timeouts += 1
            else:
                self.errors += 1
            self._open_until = self._clock() + self._breaker_s
        log.warning("inference cache bypassed: %s", reason)
