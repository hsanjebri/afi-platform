"""Redis Streams transport for the event bus, with at-least-once consumers.

One stream; one consumer group per role (api, worker, voice). An entry is acknowledged only after its
handlers ran and none raised. A failing entry stays pending and is reclaimed after `min_idle_ms`; it is
dead-lettered (stream `<stream>:dead`) when handlers raised `max_attempts` times. That decision rests only
on the explicit failure count (hash `<stream>:failures`, field `<group>:<entry id>`), never on Redis's
delivery counter, which a claim increments before any handler runs.

Every write that touches both the pending list and the count hash is one Lua script, so a crash leaves
all of it applied or none of it. Logs carry event names, entry ids, counts and exception classes, never a
payload, an exception message or a handler repr.
"""
import threading
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any, Literal

import redis
from kernel.events import EventBus, EventDecodeError, decode_event
from kernel.telemetry import get_logger

log = get_logger("kernel.events_redis")

DEFAULT_MAXLEN = 10_000
MAX_ATTEMPTS = 5
RECLAIM_IDLE_MS = 60_000

_CONNECT_TIMEOUT = 2
_COMMAND_TIMEOUT = 2
_BACKOFF_START = 1.0
_BACKOFF_MAX = 30.0

_CONNECTION_ERRORS = (redis.exceptions.ConnectionError, redis.exceptions.TimeoutError)


def dead_letter_key(stream: str) -> str:
    return f"{stream}:dead"


def failure_count_key(stream: str) -> str:
    return f"{stream}:failures"


# KEYS: stream, failures. ARGV: group, id.
_ACK = """
local n = redis.call('XACK', KEYS[1], ARGV[1], ARGV[2])
pcall(redis.call, 'HDEL', KEYS[2], ARGV[1] .. ':' .. ARGV[2])
return n
"""

# KEYS: stream, failures. ARGV: group, consumer, id. Returns the new count, or nil when the entry is not
# pending to this consumer (nothing is written then).
_COUNT = """
local p = redis.call('XPENDING', KEYS[1], ARGV[1], ARGV[3], ARGV[3], 1)
if #p == 0 or p[1][2] ~= ARGV[2] then
  return false
end
return redis.call('HINCRBY', KEYS[2], ARGV[1] .. ':' .. ARGV[3], 1)
"""

# KEYS: stream, dead, failures. ARGV: group, consumer, id, dead maxlen, then field/value pairs.
# Dead-letter write first: if it fails the script aborts before the XACK.
_DEAD = """
local p = redis.call('XPENDING', KEYS[1], ARGV[1], ARGV[3], ARGV[3], 1)
if #p == 0 or p[1][2] ~= ARGV[2] then
  return 0
end
redis.call('XADD', KEYS[2], 'MAXLEN', '~', ARGV[4], '*', unpack(ARGV, 5))
redis.call('XACK', KEYS[1], ARGV[1], ARGV[3])
pcall(redis.call, 'HDEL', KEYS[3], ARGV[1] .. ':' .. ARGV[3])
return 1
"""

# KEYS: stream, failures. ARGV: group, consumer, ids... Returns {gone ids, claimed entries}.
_CLAIM_OWN = """
local gone = {}
local claimed = {}
for i = 3, #ARGV do
  local id = ARGV[i]
  local p = redis.call('XPENDING', KEYS[1], ARGV[1], id, id, 1)
  if #p > 0 and p[1][2] == ARGV[2] then
    if #redis.call('XRANGE', KEYS[1], id, id) == 0 then
      redis.call('XACK', KEYS[1], ARGV[1], id)
      pcall(redis.call, 'HDEL', KEYS[2], ARGV[1] .. ':' .. id)
      gone[#gone + 1] = id
    else
      local r = redis.call('XCLAIM', KEYS[1], ARGV[1], ARGV[2], 0, id)
      if #r > 0 then
        claimed[#claimed + 1] = r[1]
      end
    end
  end
end
return {gone, claimed}
"""

# KEYS: stream, failures. ARGV: group, consumer, min idle ms, start id, count. Returns the XAUTOCLAIM reply
# {next cursor, claimed entries, deleted ids}; the count fields of the deleted ids are removed in the same script.
_RECLAIM = """
local r = redis.call('XAUTOCLAIM', KEYS[1], ARGV[1], ARGV[2], ARGV[3], ARGV[4], 'COUNT', ARGV[5])
for _, id in ipairs(r[3] or {}) do
  pcall(redis.call, 'HDEL', KEYS[2], ARGV[1] .. ':' .. id)
end
return {r[1], r[2], r[3] or {}}
"""


def _text(value: Any) -> str:
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)


def _fields_to_dict(flat: list) -> dict[bytes, bytes]:
    return {flat[i]: flat[i + 1] for i in range(0, len(flat) - 1, 2)}


class RedisStreamTransport:
    """Implements `kernel.events.Transport`: one XADD per event, trimmed approximately to `maxlen`."""

    def __init__(self, url: str, stream: str, *, maxlen: int = DEFAULT_MAXLEN, client=None):
        self._stream = stream
        self._maxlen = maxlen
        self._client = client or redis.Redis.from_url(
            url, socket_connect_timeout=_CONNECT_TIMEOUT, socket_timeout=_COMMAND_TIMEOUT
        )

    def send(self, envelope: str) -> None:
        """Errors propagate (the bus logs them)."""
        self._client.xadd(self._stream, {"event": envelope}, maxlen=self._maxlen, approximate=True)


class RedisStreamConsumer:
    def __init__(
        self, url: str, stream: str, group: str, consumer: str, bus: EventBus, *,
        block_ms: int = 1000, batch: int = 100, min_idle_ms: int = RECLAIM_IDLE_MS,
        max_attempts: int = MAX_ATTEMPTS, maxlen: int = DEFAULT_MAXLEN, client=None,
        start_id: Literal["$", "0"] = "$",
    ):
        if start_id not in ("$", "0"):
            raise ValueError('start_id must be "$" or "0"')
        self._start_id = start_id
        self._stream = stream
        self._dead = dead_letter_key(stream)
        self._failures = failure_count_key(stream)
        self._group = group
        self._consumer = consumer
        self._bus = bus
        self._block_ms = block_ms
        self._batch = batch
        self._min_idle_ms = min_idle_ms
        self._max_attempts = max_attempts
        self._maxlen = maxlen
        self._owns_clients = client is None
        if client is None:
            self._control = redis.Redis.from_url(
                url, socket_connect_timeout=_CONNECT_TIMEOUT, socket_timeout=_COMMAND_TIMEOUT
            )
            self._read = redis.Redis.from_url(
                url, socket_connect_timeout=_CONNECT_TIMEOUT, socket_timeout=block_ms / 1000 + 2
            )
        else:
            self._control = self._read = client
        self._ack = self._control.register_script(_ACK)
        self._count = self._control.register_script(_COUNT)
        self._dead_script = self._control.register_script(_DEAD)
        self._claim_own = self._control.register_script(_CLAIM_OWN)
        self._reclaim_script = self._control.register_script(_RECLAIM)
        self._claim_cursor = "0-0"
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- group -------------------------------------------------------------------------------

    def ensure_group(self) -> None:
        try:
            self._control.xgroup_create(self._stream, self._group, id=self._start_id, mkstream=True)
        except redis.exceptions.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    # -- one entry ---------------------------------------------------------------------------

    def _acknowledge(self, entry_id: str) -> None:
        self._ack(keys=[self._stream, self._failures], args=[self._group, entry_id])

    def _dead_letter(self, entry_id: str, raw: bytes, reason: str) -> bool:
        """True when the entry was dead-lettered; False on a failed write (the entry stays pending)."""
        args = [
            self._group, self._consumer, entry_id, self._maxlen,
            "event", raw, "entry", entry_id, "group", self._group, "consumer", self._consumer,
            "reason", reason, "at", datetime.now(UTC).isoformat(),
        ]
        try:
            moved = self._dead_script(keys=[self._stream, self._dead, self._failures], args=args)
        except redis.exceptions.ResponseError as exc:
            log.error("event dead letter write failed: entry %s (%s)", entry_id, type(exc).__name__)
            return False
        if moved:
            log.warning("event dead-lettered: entry %s group %s", entry_id, self._group)
        return bool(moved)

    def _process(self, entry_id: str, fields: dict) -> bool:
        """Rules 1-3 of the delivery contract. True when the entry was acknowledged after delivery."""
        raw = fields.get(b"event", b"")
        try:
            event = decode_event(raw)
        except EventDecodeError as exc:
            self._dead_letter(entry_id, raw, f"undecodable: {exc}")
            return False
        delivery = self._bus.deliver(event)
        if delivery.failed == 0:
            try:
                self._acknowledge(entry_id)
            except redis.exceptions.ResponseError as exc:
                log.error("event acknowledgement failed: entry %s (%s)", entry_id, type(exc).__name__)
                return False
            return True
        try:
            count = self._count(
                keys=[self._stream, self._failures], args=[self._group, self._consumer, entry_id]
            )
        except redis.exceptions.ResponseError as exc:
            log.error("event failure count not written: entry %s (%s)", entry_id, type(exc).__name__)
            return False
        if count is None:
            return False  # taken over by another consumer meanwhile
        if int(count) < self._max_attempts:
            log.warning("event handler failure counted: %s %s count %d", event.name, event.id, int(count))
            return False
        self._dead_letter(entry_id, raw, f"handlers failed {self._max_attempts} times")
        return False

    def _process_all(self, entries: Iterable[tuple[Any, dict]]) -> int:
        acked = 0
        for entry_id, fields in entries:
            if self._stop.is_set():
                break  # the rest stays pending and is recovered later
            if self._process(_text(entry_id), fields or {}):
                acked += 1
        return acked

    # -- recovery and polling ----------------------------------------------------------------

    def recover(self) -> int:
        """One bounded pass over this consumer's own pending entries. Returns entries acknowledged."""
        acked = 0
        cursor = "-"
        while not self._stop.is_set():
            page = self._control.xpending_range(
                self._stream, self._group, cursor, "+", self._batch, self._consumer
            )
            if not page:
                break
            ids = [_text(row["message_id"]) for row in page]
            cursor = f"({ids[-1]}"
            gone, claimed = self._claim_own(
                keys=[self._stream, self._failures], args=[self._group, self._consumer, *ids]
            )
            for entry_id in gone:
                log.warning("event entry lost before acknowledgement (trimmed or deleted): %s", _text(entry_id))
            acked += self._process_all((entry[0], _fields_to_dict(entry[1])) for entry in claimed)
        return acked

    def poll_once(self, block_ms: int | None = None) -> int:
        """Reclaim idle entries, then read new ones. Returns entries acknowledged after delivery."""
        block = self._block_ms if block_ms is None else block_ms
        try:
            acked = self._reclaim()
            acked += self._read_new(block)
        except redis.exceptions.ResponseError as exc:
            if "NOGROUP" not in str(exc):
                raise
            self.ensure_group()
            return 0
        return acked

    def _reclaim(self) -> int:
        next_cursor, claimed, deleted = self._reclaim_script(
            keys=[self._stream, self._failures],
            args=[self._group, self._consumer, self._min_idle_ms, self._claim_cursor, self._batch],
        )
        self._claim_cursor = _text(next_cursor)
        for entry_id in deleted:
            log.warning("event entry lost before acknowledgement (trimmed or deleted): %s", _text(entry_id))
        return self._process_all((entry[0], _fields_to_dict(entry[1])) for entry in claimed)

    def _read_new(self, block_ms: int) -> int:
        reply = self._read.xreadgroup(
            self._group, self._consumer, {self._stream: ">"}, count=self._batch,
            block=block_ms if block_ms > 0 else None,
        )
        acked = 0
        for _stream, entries in reply or []:
            acked += self._process_all(entries)
        return acked

    # -- lifecycle ---------------------------------------------------------------------------

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        try:
            self.ensure_group()
        except Exception as exc:
            log.warning("event consumer could not ensure its group (%s)", type(exc).__name__)
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name=f"events-{self._group}", daemon=True
        )
        self._thread.start()

    def _run(self) -> None:
        backoff = _BACKOFF_START
        needs_setup = True
        while not self._stop.is_set():
            try:
                if needs_setup:
                    self.ensure_group()
                    self.recover()
                    needs_setup = False
                self.poll_once()
                backoff = _BACKOFF_START
            except _CONNECTION_ERRORS as exc:
                log.warning(
                    "event consumer lost Redis (%s); retrying in %.0f s", type(exc).__name__, backoff
                )
                needs_setup = True
                if self._stop.wait(backoff):
                    break
                backoff = min(backoff * 2, _BACKOFF_MAX)
            except Exception as exc:
                log.error("event consumer loop error (%s); retrying in %.0f s", type(exc).__name__, backoff)
                if self._stop.wait(backoff):
                    break
                backoff = min(backoff * 2, _BACKOFF_MAX)

    def stop(self, timeout: float = 5.0) -> bool:
        """True when the thread ended; False (and a warning) when a handler is still running."""
        self._stop.set()
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        if thread.is_alive():
            log.warning("event consumer still busy after %.1f s; it stops after the entry in hand", timeout)
            return False
        if self._owns_clients:
            for client in {id(self._control): self._control, id(self._read): self._read}.values():
                try:
                    client.close()
                except Exception:
                    pass
        return True


__all__ = [
    "DEFAULT_MAXLEN", "MAX_ATTEMPTS", "RECLAIM_IDLE_MS", "RedisStreamConsumer", "RedisStreamTransport",
    "dead_letter_key", "failure_count_key",
]
