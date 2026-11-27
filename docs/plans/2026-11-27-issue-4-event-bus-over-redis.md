# Event bus over Redis across api, worker and voice

- **Issue:** #4 (folds in #67: events published by the worker never reach the API process)
- **Status:** Approved (after Codex rounds 1, 2 and final, and the decision-maker's ordered fix on failure
  counting)
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/kernel` (`events.py`, new `events_redis.py`, `config.py`, `testing.py`),
  `platform/app` (new `bus.py`, `api.py`, `worker.py`, `voice.py`, `cli.py`), `platform/conftest.py`,
  `platform/pyproject.toml` (pytest marker only), `docker-compose.yml`, `.env.example`, `README.md`
- **Plan item:** S1-03 (Bus d'événements) · phase 1 · wave 1
- **Date:** 2026-11-27
- **Base branch: stacked on #82.** The branch `issue-4-event-bus-over-redis` is cut from
  `origin/issue-3-database-schema-per-module-migrations` (pull request #82, not merged), because both change
  the shared settings, `platform/conftest.py`, the Compose stack, `.env.example` and the README. **Its pull
  request must target `issue-3-database-schema-per-module-migrations`, not `main`**, until #82 merges. All
  `path:line` evidence below is read on that base.

## Context

Modules publish facts on a bus (`proc_contracts.alert_raised`, `proc_contracts.step_recorded`), but the bus
is an in-process object: an event lives and dies inside the process that published it. The daily alert task
runs in the Celery worker and publishes every alert on the worker's private bus, where nothing subscribes,
so the alerts never reach the API or any other process (#67). The architecture says modules publish on an
internal bus, handlers run in `worker` through Redis, and callers do not change when the transport changes.

This plan gives the existing `EventBus` a pluggable transport and adds a Redis Streams transport and
consumer. Callers keep `bus.publish(Event(...))` and `bus.subscribe(name, handler)` unchanged. Each
long-running entry point (`api`, `worker`, `voice`) attaches the Redis transport and runs a consumer in its
own consumer group, so every role receives every event and, inside one role, each event is handled by one
consumer. Delivery is at least once: an entry is acknowledged only after its handlers have run, unacknowledged
entries are reclaimed, and an entry that cannot be decoded or keeps failing goes to a dead-letter stream.
Tests and single-process tools keep the in-memory mode.

Done when (from #4 and #67): an event published in one process is received by a subscriber in another, and
a subscriber in another process receives the worker's daily alert events, each proven by a test that spawns
a second process. The repository is public: every fixture is synthetic (`"synthetic-1"` style ids), never a
row from `data/`.

### Decision-maker's ruling (recorded on #4 before the audit)

1. **At least once.** A consumer acknowledges an entry only after its handlers have run. On start, it
   reclaims entries its group read but never acknowledged: its own consumer's pending entries, and entries
   idle beyond a threshold from dead consumers of the same group. An entry that cannot be decoded, or whose
   handlers keep failing after a small fixed number of attempts, moves to a dead-letter stream with the
   reason and is then acknowledged.
2. **Handlers tolerate a repeat.** Every event carries an id; the bus documents that a handler may see the
   same id twice. No deduplication store in this issue.
3. **Publishing.** If the transport is unreachable, the publisher logs the event name and id (never the
   payload) and the caller continues. No outbox (out of scope).
4. **Retention.** Approximate trimming at a configurable length; trimming an entry no group has acknowledged
   is a stated limit, written in the README section.
5. **Default transport.** `redis` in the running stack, `memory` in the test suite.

## Current state

Bus (`platform/kernel/events.py`, all real code, no stubs):

- `:1-4` docstring: "In-process event bus ... A Redis/Celery transport can replace `publish` later without
  changing callers."
- `:17-22` `Event` is a frozen dataclass `(name: str, payload: dict[str, Any], source: str, at: datetime =
  now(UTC))`. No id, no serialization.
- `:28-48` `EventBus`: `subscribe(name, handler)` (`:32`, exact name or `"*"`), `unsubscribe` (`:36`),
  `publish(event) -> int` (`:40`) calls exact-name handlers then `"*"` handlers synchronously, logs and
  swallows each handler exception (`:43-48`), returns the number that succeeded.
- `:52` `bus = EventBus()` process-wide; no reset helper.

Publishers (only two, both ignore the return value, both pass JSON-safe payloads via
`model_dump(mode="json")`):

- `platform/app/worker.py:31` in `daily_alerts` (`:24-32`): `bus.publish(Event("proc_contracts.alert_raised",
  a.model_dump(mode="json"), "proc_contracts"))` per alert, returns `{"alerts": n, "by_level": {...}}`.
- `platform/modules/proc_contracts/service.py:132` in `record_event` (`:121`): publishes
  `proc_contracts.step_recorded` after `repo.apply_event`. Called from the API route
  `modules/proc_contracts/adapters/http.py:42` and the CLI `app/cli.py:45-54` (`_record_step`).

Subscribers: none in production. Only tests subscribe: `kernel/tests/test_events_telemetry.py:6,14` (own
`EventBus()` instances), `modules/proc_contracts/tests/test_events.py:28-35` (global bus, step_recorded),
`app/tests/test_entry_points.py:19-32` (global bus, alert_raised, marked `afi_data`, skipped in CI).

Entry points:

- `platform/app/worker.py:11` `Celery("afi_platform", broker=redis_url, backend=redis_url)`; `:13-15` beat
  schedule `rassed-daily-alerts` at 07:00; no Celery signal hooks; run as `celery -A app.worker worker -B`
  (`docker-compose.yml:61`).
- `platform/app/api.py:20` plain `FastAPI(...)`, no lifespan, no startup hook.
- `platform/app/voice.py` stub FastAPI app with only `GET /health`.
- `platform/app/cli.py:57` `main(argv)`, ending in `return args.func(args)`; `_record_step` (`:45-54`) calls
  `record_event` and returns 2 on `EventRejected` or `ReadOnlyStore`.

Settings (`platform/kernel/config.py`, from #82): `Settings` `:65-73`, no env prefix, `env_file=REPO_ROOT /
".env"` (`:66`); fields `database_url`, `redis_url` (`:70`, default `redis://localhost:6379/0`, alias
`REDIS_URL`), `as_of`, `rassed`; `get_settings()` is `lru_cache`d (`:113`).
`platform/kernel/tests/test_config.py:48` pins the exact field set
`{"database_url", "redis_url", "as_of", "rassed"}`; `_isolate` (`:10-14`) deletes the env vars it knows.

Dependencies and tooling: `redis>=5.0` is already a direct dependency (`platform/pyproject.toml:25`), so no
dependency change. Pytest markers `:45-47` are `integration` (PostgreSQL) and `afi_data`. Import-linter
(`pyproject.toml:51-77`): `kernel` may not import `modules` or `app`; `modules` may not import `app`;
external packages are unconstrained. `platform/conftest.py:7-8` sets `AS_OF` and `RASSED_TENDER_SOURCE` with
`setdefault`; `:29` autouse fixture migrates the database for `integration` tests.

Tests and CI: `.github/workflows/tests.yml` runs `lint-imports` and `pytest -rs` with no `services:` block
(no Redis, no PostgreSQL). PostgreSQL tests skip through `kernel/db.py:21-27` `db_available()` and a
per-file `_skip_without_db()` (`kernel/tests/test_testing.py:38-40`). The one existing second-process test is
`kernel/tests/test_migrations_all.py:151-160` (`subprocess.run([sys.executable, "-m", ...],
cwd=PLATFORM_DIR, env=os.environ | {...}, timeout=300)`, `PLATFORM_DIR` at `:28`). `app/tests/test_api.py:9`
uses `TestClient(app)` without a `with` block, so no lifespan runs in existing tests.

Compose (`docker-compose.yml`): `x-platform` anchor `:1-14` sets `REDIS_URL: redis://redis:6379/0` (`:11`);
`redis` `:33-36` (`redis:7-alpine`) has no healthcheck; `api` `:46-55` and `worker` `:59-68` depend on redis
with `service_started` (`:53`, `:66`); no `voice` service. `.env.example:11-12` has only `REDIS_URL`.
README: `:27` lists the bus under `kernel/`, `:78` worker command, `:184` env table row for `REDIS_URL`; no
section on the event bus.

**What does not exist**

- No cross-process transport, no Redis client code anywhere in `platform/` (Redis is only the Celery broker).
- No event id, no envelope, no encoding or decoding of `Event`.
- No consumer loop in any process, no Celery signal hook, no FastAPI lifespan.
- No production subscriber at all.
- No settings for the transport, the stream name or its length.
- No Redis test helper (`redis_available`, unique stream names), no `redis` pytest marker, no Redis in CI.
- No `voice` service in Compose (out of scope here: S1-12).

## Approach

**Transport behind the existing bus.** `EventBus` keeps `subscribe`, `unsubscribe` and `publish`, and gains:

- `deliver(event) -> Delivery(ok, failed)`: the current local delivery loop moved out of `publish`
  (exact name first, then `"*"`, a failing handler skipped and the others run), now also counting
  failures. **Failure logs carry no payload:** the current `log.exception("event handler failed: %s -> %r",
  ...)` (`events.py:48`) writes the exception message, the traceback's last line and the handler's `repr`,
  any of which can contain payload values (a handler raising `ValueError(event.payload["note"])`). It is
  replaced by `log.error("event handler failed: %s %s -> %s: %s at %s:%d", name, id, handler qualified name,
  exception class name, file, line of the innermost traceback frame)`, with no `exc_info`, no message and no
  `repr`. The same rule holds for every log line the consumer writes.
- `dispatch(event) -> int`: `deliver(event).ok`, the old return value.
- `use_transport(transport | None)` and a read-only `transport` property.
- `publish(event)`: first encodes the event to its JSON envelope (this also validates that the payload is
  JSON-serialisable, in both modes, so a bad payload fails in tests rather than in production). With no
  transport (the default, "memory" mode) it returns `dispatch(event)` exactly as today. With a transport it
  sends the envelope, runs **no** local handler (handlers run in consumers) and returns `0` (handlers run
  now). A send failure is logged at ERROR with the event name and id, never the payload, and is **not**
  raised (ruling 3): a step a person confirmed must not fail because Redis is down, and both existing events
  are derivable from stored state.

**Redis Streams, one consumer group per role.** One stream (setting `EVENTS_STREAM`, default
`afi:events`). Publishing is `XADD <stream> MAXLEN ~ <EVENTS_MAXLEN> * event <envelope>`. Each long-running
process runs a consumer thread in the group named after its role (`api`, `worker`, `voice`), consumer name
`<role>-<hostname>` (stable across a restart of the same container, so "its own pending entries" is
meaningful). Groups give fan-out across roles and competing consumers inside a role, which is "handlers run
in worker". A group is created with `$` and `MKSTREAM`: it sees events published after it exists, never
history.

**At-least-once processing (ruling 1).** For each entry a consumer holds:

1. If it cannot be decoded: dead-letter it (the `DEAD` script below) with reason `"undecodable: <error>"`
   (no handler can run, so no failure needs counting).
2. Otherwise `bus.deliver(event)`. If no handler failed (including when there is no handler): acknowledge
   it (the `ACK` script).
3. If at least one handler raised: count the failure (the `COUNT` script), once for this delivery. If the
   script reports the entry is no longer pending to this consumer (another consumer reclaimed it meanwhile),
   do nothing more. If the new count is below `max_attempts` (fixed, default 5), leave the entry pending and
   log a WARNING with name, id and count; it is reclaimed later. If the count has reached `max_attempts`,
   dead-letter it with reason `"handlers failed <max_attempts> times"`.

**Server-side scripts, so the count and the pending state never drift apart (final round).** Every write
that touches both the pending list and the failure-count hash is one Lua script (`register_script`), which
Redis runs atomically: a crash or lost connection leaves either all of it applied or none of it.

- `ACK(stream, failures, group, id)`: `XACK`, then `HDEL <failures> <group>:<id>` (with `pcall`, so a
  wrong-typed hash cannot abort an acknowledgement that has no count to remove).
- `COUNT(stream, failures, group, consumer, id)`: if `XPENDING <stream> <group> <id> <id> 1` shows the entry
  pending **to this consumer**, `HINCRBY` and return the new count; otherwise write nothing and return nil.
  So a count is never created for an entry that another consumer has taken over or acknowledged.
- `DEAD(stream, dead, failures, group, consumer, id, maxlen, fields...)`: if the entry is still pending to
  this consumer, `XADD <dead> MAXLEN ~ maxlen * fields...` first, then `XACK`, then `HDEL` (with `pcall`);
  otherwise nothing. If the `XADD` fails, the script aborts before the `XACK` (the entry stays pending with
  its count).
- `CLAIM_OWN(stream, failures, group, consumer, ids...)` (recovery, see below): for each id, if it is no
  longer pending to this consumer, skip it; if it is pending to this consumer but absent from the stream
  (`XRANGE <stream> <id> <id>` empty), `XACK` it, `HDEL` its count and return it as *gone*; otherwise claim
  it (`XCLAIM ... 0`) and return the entry.

Invariant: a field exists in `<stream>:failures` only for an entry that was pending to the counting consumer
when it was written, and it is removed in the same atomic step as that entry's acknowledgement or dead
letter, or when the entry is found gone. The only fields that can outlive their entry are those of entries
trimmed or deleted while pending and not yet swept; every sweep (`XAUTOCLAIM`'s deleted ids, `CLAIM_OWN`'s
gone ids) removes them, so the hash stays bounded by the pending entries plus one sweep's backlog.

**Failure evidence (decision-maker's ordered fix, round 2).** An entry is dead-lettered for handler failure
only on evidence that its handlers ran and raised: the explicit failure count in the hash
`<stream>:failures`, field `<group>:<entry id>`, incremented only after `deliver` reported a failure. Redis's
own delivery counter is **never** used for this decision, because `XCLAIM` and `XAUTOCLAIM` increment it
when a batch is claimed, before any handler runs (an interrupted recovery would otherwise push an untouched
entry over the limit). Consequences:

- An interruption while handlers run (process killed, or any `BaseException` such as `KeyboardInterrupt` or
  `SystemExit`, which `deliver` does not catch) records nothing: the entry stays pending, is reclaimed, and
  its handlers run again.
- If the failure-count write itself fails (Redis error), the entry stays pending, is not acknowledged and not
  dead-lettered, and an ERROR names the entry id; it is retried after `min_idle_ms`. An entry is never
  dead-lettered on an uncounted failure.
- If the dead-letter write fails, the `DEAD` script aborts before acknowledging: the entry stays pending with
  its count; on the next attempt the handlers run again, and if they fail again the count (at or above the
  limit) sends it straight to the dead letter; if they succeed it is acknowledged and the count removed.
- The count is removed when the entry is acknowledged or dead-lettered, and when Redis reports the entry gone
  (see retention below). In tests, `temporary_stream` deletes the hash.

Where entries come from, in this order:

- **On start** (`recover`, run as the first step of the consumer's thread, never inside `start()`, so it
  can never hold up the API's startup or the worker's ready callback): the consumer's own pending entries,
  in **one bounded pass**. It pages through `XPENDING <stream> <group> <start> + <batch> <consumer>` with an
  exclusive cursor (`(<last id seen>`), passes each page's ids to the `CLAIM_OWN` script and processes the
  entries it returns. The listing is only a hint: `CLAIM_OWN` re-checks every id atomically, so an entry
  another consumer acknowledged or took over after the listing is simply skipped (never reported as lost),
  and an entry still pending to this consumer but absent from the stream is the only one reported *gone*
  (logged at WARNING with its id, acknowledged, count removed). This replaces relying on what `XCLAIM`
  returns, because Redis 7 `XCLAIM` silently drops deleted entries and a missing reply does not prove a loss.
  Each entry is visited at most once per pass, the pass ends at the first empty page,
  and entries left pending (a handler failed, or the dead-letter write failed) are left to the regular
  reclaim below, which waits `min_idle_ms` between attempts, so a stuck entry costs one attempt per idle
  period, never a busy loop.
- **Each poll**: `XAUTOCLAIM` of entries of the group idle for at least `min_idle_ms` (default 60 s), from any
  consumer, including its own failed ones, **resuming from the cursor the previous call returned** (kept on
  the consumer, starting at `0-0`, back to `0-0` when Redis returns `0-0` after a full sweep). Redis
  examines at most 10 × COUNT pending entries per call, so restarting at `0-0` each time could revisit the
  same ineligible prefix forever and never reach an eligible entry behind it; the kept cursor guarantees
  every pending entry is examined within one sweep. Then `XREADGROUP ... >` with `BLOCK` for new entries.

**Subscribe before consuming.** A consumer acknowledges an event that has no handler in its process
(nothing failed). Handlers must therefore be subscribed before the consumer starts: modules and the entry
points subscribe at import or before `connect`, the worker subscribes its logger before starting its
consumer, and the tests that start a consumer in a child process wait for a readiness line printed after
subscription and connection.

Entries that `XAUTOCLAIM` reports as deleted, or that `CLAIM_OWN` finds gone during recovery (trimmed or
removed before any acknowledgement, Redis 7), are logged at WARNING with their entry ids and their failure
counts removed (`HDEL` with the group prefix); that is the stated retention limit (ruling 4).

**Time bounds.** Two Redis clients per consumer: a *control* client (`socket_connect_timeout=2`,
`socket_timeout=2`) for group creation, claims, acknowledgements, counts and dead letters, and a *read*
client (`socket_connect_timeout=2`, `socket_timeout=block_ms / 1000 + 2`) used only for the blocking
`XREADGROUP`. A Redis that accepts TCP but never answers therefore costs at most 2 s per control command and
`block_ms / 1000 + 2` s per read, then raises `TimeoutError`, which the loop treats like a lost connection
(warning, interruptible backoff). With the default `block_ms=1000`:

- `start()` returns within 5 s whatever Redis does (one bounded `ensure_group`, then the thread is started);
- `stop(timeout=5.0)` returns within `timeout`; when no handler is running, the thread ends within
  `block_ms / 1000 + 2` s (3 s) of the stop request; a running handler is never interrupted, so if one is
  still running when the timeout expires, `stop` logs a WARNING and returns False with the daemon thread
  still finishing that entry (it acknowledges nothing after the stop request other than the entry in hand).
  `stop` returns True when the thread has ended.
- The transport's client uses the same 2 s bounds, so `publish` against an unresponsive Redis returns 0
  within about 4 s (connect plus command) and never raises.

**Repeats (ruling 2).** A handler may see the same `Event.id` more than once: after a failure of any handler
on that event (all handlers of the event run again), after a crash between handling and acknowledgement, or
when a slow handler outlives `min_idle_ms` and another consumer reclaims the entry. The bus documents this;
there is no deduplication store.

Rejected: Redis pub/sub (an event published while a process restarts is lost, and every replica of a role
would handle it); delivering locally and remotely at once (a second replica of a role handles the event
twice); Celery tasks as the transport (no fan-out to the API, which is what #67 asks).

**Mode selection (ruling 5).** New settings `events_transport: Literal["memory", "redis"] = "redis"` (env
`EVENTS_TRANSPORT`), `events_stream` (env `EVENTS_STREAM`, non-empty, default `afi:events`) and
`events_maxlen` (env `EVENTS_MAXLEN`, at least 1, default 10 000). The test session forces `memory` in
`platform/conftest.py` (a plain assignment, not `setdefault`, so neither a developer's `.env` nor the
image-test containers' `EVENTS_TRANSPORT=redis` can make the suite attach to the shared stream). Redis tests
build their transport and consumer explicitly on a unique stream; child processes get
`EVENTS_TRANSPORT=redis` explicitly in their `env`.

**Wiring in the entry points** (new `platform/app/bus.py`, the only place that reads the settings for the
bus): `api` and `voice` connect in a FastAPI lifespan (attach transport, start consumer, stop and detach on
shutdown); `worker` attaches the transport on Celery `worker_init` (prefork children inherit it; redis-py
resets its connection pool after a fork), starts the consumer on `worker_ready` in the main process with a
`"*"` handler that logs each received event's name, id and source (never the payload), and stops it on
`worker_shutdown`; the `cli` attaches the transport for the duration of the command without a consumer, so
a step recorded from the command line reaches the worker and the API.

## Interfaces (the contract the units share)

`platform/kernel/events.py` (U1):

```python
ENVELOPE_VERSION = 1

@dataclass(frozen=True)
class Event:
    name: str
    payload: dict[str, Any]
    source: str
    at: datetime = field(default_factory=lambda: datetime.now(UTC))
    id: str = field(default_factory=lambda: uuid4().hex)   # new, last, so positional calls are unchanged

class Delivery(NamedTuple):
    ok: int        # handlers that returned
    failed: int    # handlers that raised (each logged without payload, see Approach)

class EventDecodeError(ValueError): ...

def encode_event(event: Event) -> str
    # json.dumps({"v": 1, "id", "name", "source", "at": at.isoformat(), "payload"},
    #            ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    # raises TypeError for a non-JSON payload, ValueError for NaN/inf or a naive `at`
def decode_event(data: str | bytes) -> Event
    # raises EventDecodeError: invalid JSON, not an object, missing or wrongly typed key,
    # v != 1, empty name, payload not an object, unparsable or naive `at`, id not a non-empty string

class Transport(Protocol):
    def send(self, envelope: str) -> None: ...

class EventBus:
    subscribe(name, handler) / unsubscribe(name, handler)      # unchanged
    def deliver(self, event: Event) -> Delivery                 # old publish loop, counting failures
    def dispatch(self, event: Event) -> int                     # deliver(event).ok
    def use_transport(self, transport: Transport | None) -> None
    @property
    def transport(self) -> Transport | None
    def publish(self, event: Event) -> int                      # see Approach
```

`platform/kernel/events_redis.py` (U4):

```python
DEFAULT_MAXLEN = 10_000
MAX_ATTEMPTS = 5
RECLAIM_IDLE_MS = 60_000

def dead_letter_key(stream: str) -> str          # f"{stream}:dead"
def failure_count_key(stream: str) -> str        # f"{stream}:failures" (hash, field "<group>:<entry id>")

class RedisStreamTransport:          # implements Transport
    def __init__(self, url: str, stream: str, *, maxlen: int = DEFAULT_MAXLEN, client=None)
        # client default: redis.Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)
    def send(self, envelope: str) -> None   # XADD stream MAXLEN ~ maxlen * {"event": envelope}; errors propagate

class RedisStreamConsumer:
    def __init__(self, url: str, stream: str, group: str, consumer: str, bus: EventBus, *,
                 block_ms: int = 1000, batch: int = 100, min_idle_ms: int = RECLAIM_IDLE_MS,
                 max_attempts: int = MAX_ATTEMPTS, maxlen: int = DEFAULT_MAXLEN, client=None)
        # clients (see Time bounds): control = from_url(url, socket_connect_timeout=2, socket_timeout=2);
        # read = from_url(url, socket_connect_timeout=2, socket_timeout=block_ms / 1000 + 2), used only by
        # the blocking XREADGROUP. `client=` (tests) replaces both.
    def ensure_group(self) -> None      # XGROUP CREATE stream group $ MKSTREAM; BUSYGROUP is success
    def recover(self) -> int
        # one bounded pass over this consumer's own pending entries: page with XPENDING stream group
        # <cursor> + batch <consumer>, cursor "-" then "(<last id>"; CLAIM_OWN each page's ids (script):
        # its "gone" ids get a WARNING (already acknowledged and uncounted by the script); process each
        # claimed entry (rules 1-3 of the Approach); stop at the first empty page. Never revisits an
        # entry in the same pass, never raises on a failed handler, count write or dead-letter write.
        # Returns entries acknowledged.
    def poll_once(self, block_ms: int | None = None) -> int
        # 1. XAUTOCLAIM stream group consumer min_idle_ms <self._claim_cursor> COUNT batch; store the
        #    returned next cursor (it is "0-0" after a full sweep); process the claimed entries; log the
        #    deleted ids it reports. 2. XREADGROUP group consumer COUNT batch BLOCK block_ms
        #    STREAMS stream >: process each entry. Returns entries acknowledged after a successful
        #    delivery (dead-lettered entries are not counted).
        # A NOGROUP error (stream or group deleted): ensure_group() and return 0.
    def start(self) -> None   # best-effort ensure_group() synchronously (bounded by the 2 s connect
                              # timeout, logged on failure), so a caller knows the group exists when start
                              # returns; then a daemon thread runs recover() once and loops poll_once until
                              # stopped; redis ConnectionError / TimeoutError: log WARNING, sleep with
                              # backoff 1 s doubling to 30 s (interruptible by stop), then ensure_group()
                              # and recover() again. Calling start twice is a no-op.
    def stop(self, timeout: float = 5.0) -> bool   # signal, join up to timeout; True if the thread ended,
                                                   # False (and WARNING) if a handler is still running;
                                                   # safe and True if never started
    @property
    def running(self) -> bool
```

Dead-letter entry fields: `event` (the raw field as read, empty string if absent), `entry` (original entry
id), `group`, `consumer`, `reason`, `at` (ISO UTC). Written with `MAXLEN ~ maxlen` before the `XACK` of the
original entry; if the dead-letter write fails, the original is not acknowledged (it will be reclaimed).
The failure-count hash `<stream>:failures` holds one integer field per entry that has a counted failure and
is neither acknowledged nor dead-lettered yet.

`platform/kernel/testing.py` (U3, additions only; U3 spells the `:dead` and `:failures` suffixes itself):

```python
def redis_available(url: str | None = None, timeout: float = 0.5) -> bool   # PING; False on any Exception
@contextmanager
def temporary_stream(url: str | None = None) -> Iterator[str]
    # yields "afi_test:events:<uuid4 hex>"; finally DEL exactly that key, "<key>:dead" and "<key>:failures" (never
    # FLUSHDB/FLUSHALL, never a pattern delete); url defaults to get_settings().redis_url
```

`platform/app/bus.py` (U5):

```python
@dataclass
class BusConnection:
    consumer: RedisStreamConsumer | None
    def close(self) -> None   # stop the consumer (if any), then bus.use_transport(None); idempotent

def consumer_name(role: str) -> str      # f"{role}-{socket.gethostname()}"
def attach_transport(settings: Settings | None = None) -> bool
    # memory mode: return False and leave the bus untouched; redis mode: attach a RedisStreamTransport
    # (redis_url, events_stream, maxlen=events_maxlen) to kernel.events.bus, return True
def start_consumer(group: str, settings: Settings | None = None) -> RedisStreamConsumer | None
    # memory mode: None; redis mode: RedisStreamConsumer(..., group, consumer_name(group), bus,
    # maxlen=events_maxlen), started
def connect(role: str, *, consume: bool, settings: Settings | None = None) -> BusConnection | None
    # memory mode: None (and logs INFO "event bus in memory mode: events stay in this process");
    # redis mode: attach_transport + (start_consumer(role) if consume)
@contextmanager
def connected(role: str, *, consume: bool, settings: Settings | None = None) -> Iterator[BusConnection | None]
    # connect, yield, close in finally
```

`settings=None` means `get_settings()`. Tests pass an explicit `Settings(...)` instead of mutating the
process environment wherever they can.

## Work units

Every unit runs from `platform/` with the environment the dispatching session provides
(`$HOME/.cache/afi-venvs/issue-4-event-bus-over-redis`). No unit installs anything or starts a service.
For Redis, implementers use the throwaway instance the dispatching session provides at
`REDIS_URL=redis://localhost:6390/0`.

Rules for every Redis test: it carries `@pytest.mark.redis`, calls a local `_skip_without_redis()`
(`if not redis_available(): pytest.skip("Redis not reachable (docker compose up -d redis)")`) as its first
line, does all its work on its own `temporary_stream()` (so its consumer groups, which live inside that key,
and its dead-letter key are unique to the test too), uses group names with a per-test prefix
(`f"g-{uuid4().hex[:8]}-api"` style) except where an entry point's real role name is under test, never runs
`FLUSHDB`, `FLUSHALL` or a pattern delete, and deletes only keys it created. Redis URL in tests:
`get_settings().redis_url`. Every fixture is synthetic.

### U1: Event envelope, transport hook and delivery in the kernel bus

- **Module:** `platform/kernel`
- **Depends on:** none
- **Files:** `platform/kernel/events.py`, `platform/kernel/tests/test_events_codec.py` (new). Must not edit
  `platform/kernel/tests/test_events_telemetry.py`, which must stay green unchanged.
- **Change:** implement the `kernel/events.py` interface above. Add `id` as the last `Event` field. Move the
  delivery loop of `publish` into `deliver`, keeping its order (exact name, then `"*"`) and its rule (a
  failing handler is skipped, the others run), counting failures; it catches `Exception` only, so a
  `BaseException` (`KeyboardInterrupt`, `SystemExit`, an interruption) propagates and nothing is counted; `dispatch` returns `deliver(...).ok`.
  **Replace** the `log.exception("event handler failed: %s -> %r", ...)` at `events.py:48` with the
  payload-free failure record described in the Approach (`log.error`, no `exc_info`, no exception message,
  no handler `repr`). `publish` encodes first (raising on a bad payload or naive `at` before anything is
  delivered or sent), then dispatches (no transport) or sends and returns 0 (transport); a transport
  exception is caught and logged at ERROR as `"event not sent: %s %s (%s)"` with name, id and the exception
  class name only. `EventDecodeError` messages name the defect (`"missing key: name"`, `"invalid JSON at
  position 12"`, `"unsupported version"`), never a value from the envelope. Rewrite the module docstring:
  two modes; with a transport, handlers run in the consumers of each role; delivery is at least once, so a
  handler may see the same `Event.id` more than once and must tolerate it; subscribe before a consumer
  starts; `publish` never raises on transport failure; logs never carry payloads. No `redis` import here.
- **Tests** (`kernel/tests/test_events_codec.py`, all run without Redis):
  - `test_round_trip_preserves_every_field`: id, name, source, `at` with a non-UTC offset (`+01:00`), and a
    payload with nested dict, list, `None`, bool, int, float and Arabic text.
  - `test_events_get_distinct_ids` and `test_positional_construction_still_works` (`Event(name, payload,
    source)`).
  - `test_encode_rejects_non_json_payload` parametrised: a `datetime`, a `set`, `float("nan")`,
    `float("inf")`; and `test_encode_rejects_naive_at`.
  - `test_decode_rejects` parametrised: invalid JSON, a JSON list, missing `v`, `v` = 2, missing `name`, empty
    `name`, payload a list, `at` unparsable, `at` naive, `id` not a string, `id` empty; each raises
    `EventDecodeError`, and the error text does not contain a synthetic marker placed in the payload.
  - `test_decode_accepts_bytes`.
  - `test_publish_rejects_bad_payload_before_delivery`: memory mode, a subscriber, a `set` in the payload:
    raises, subscriber not called.
  - `test_deliver_counts_ok_and_failed`: exact before wildcard; one failing handler of three gives
    `Delivery(ok=2, failed=1)`; no handler gives `Delivery(0, 0)`; `dispatch` returns `ok`.
  - `test_deliver_lets_base_exceptions_through`: a handler raising a `BaseException` subclass propagates out
    of `deliver`.
  - `test_handler_failure_log_has_no_payload`: a handler raises `ValueError(marker)` where `marker` is a
    synthetic string also present in the payload; `caplog.text` and every record's `exc_text` (must be
    `None`) contain the event name, id, the handler's qualified name and `ValueError`, and never `marker`.
  - `test_publish_with_transport_sends_envelope_and_runs_no_handler`: fake transport recording envelopes;
    one envelope equal to `encode_event(event)`, local subscriber not called, return 0.
  - `test_failing_transport_is_logged_not_raised`: a fake transport raising `RuntimeError(marker)`; caplog has
    an ERROR record containing the name and the id and not the marker, nor a payload value; return 0.
  - `test_detaching_transport_restores_local_delivery`.
- **Done when:** `pytest kernel/tests/test_events_codec.py kernel/tests/test_events_telemetry.py
  modules/proc_contracts/tests/test_events.py -rs` is green and `lint-imports` passes.

### U2: Event bus settings

- **Module:** `platform/kernel`
- **Depends on:** none
- **Files:** `platform/kernel/config.py`, `platform/kernel/tests/test_config.py`
- **Change:** add to `Settings` (after `redis_url`) `events_transport: Literal["memory", "redis"] =
  "redis"`, `events_stream: str = Field("afi:events", min_length=1)` and `events_maxlen: int =
  Field(10_000, ge=1)`, read from `EVENTS_TRANSPORT`, `EVENTS_STREAM` and `EVENTS_MAXLEN` (no prefix, no
  legacy alias). In the test file: add the three names to those `_isolate` deletes, and update the pinned
  field set at `:48` to include the three fields.
- **Tests** (`kernel/tests/test_config.py`): `test_event_settings_defaults` (`redis`, `afi:events`, 10 000,
  with an isolated environment); `test_event_settings_from_env` (`memory`, a custom stream, `500`);
  `test_event_transport_rejects_unknown` parametrised `"kafka"`, `""`, `"REDIS"` -> `ValidationError`;
  `test_event_stream_rejects_empty`; `test_event_maxlen_bounds`: `0` and `-1` rejected, `1` accepted.
- **Done when:** `pytest kernel/tests/test_config.py -rs` is green.

### U3: Redis test helpers and marker

- **Module:** `platform/kernel`
- **Depends on:** none (uses only `get_settings().redis_url`, which exists on the base branch)
- **Files:** `platform/kernel/testing.py` (additions only, keep every existing helper unchanged),
  `platform/kernel/tests/test_testing_redis.py` (new), `platform/pyproject.toml` (add the marker
  `"redis: needs a running Redis (docker compose up -d redis)"` to `markers`; nothing else).
- **Change:** implement `redis_available` and `temporary_stream` exactly as in Interfaces (the keys are
  spelled `f"{name}:dead"` and `f"{name}:failures"` here, matching `dead_letter_key` and
  `failure_count_key` in U4, without importing them).
- **Tests** (`kernel/tests/test_testing_redis.py`): `test_redis_available_false_on_unreachable`
  (`redis://127.0.0.1:1/0`, returns False within 2 s) and `test_temporary_stream_names_are_unique` (no
  Redis); `@pytest.mark.redis test_temporary_stream_deletes_only_its_keys`: inside the block create the
  stream, its `:dead` and `:failures` keys and an unrelated `afi_test:other:<uuid>` key; after the block
  (also when the body raises) the stream and its two companion keys are gone and the other key still exists
  (then delete that other key, which the test created).
- **Done when:** `pytest kernel/tests/test_testing_redis.py kernel/tests/test_testing.py -rs` is green with
  Redis and skips the Redis test cleanly without it.

### U4: Redis Streams transport and at-least-once consumer

- **Module:** `platform/kernel`
- **Depends on:** U1 (imports `Event`, `EventBus`, `Delivery`, `encode_event`, `decode_event`,
  `EventDecodeError`), U3 (tests use `redis_available`, `temporary_stream` and the `redis` marker)
- **Files:** `platform/kernel/events_redis.py` (new), `platform/kernel/tests/test_events_redis.py` (new:
  transport, groups, lifecycle), `platform/kernel/tests/test_events_redis_delivery.py` (new: the
  at-least-once and dead-letter tests).
- **Change:** implement `kernel/events_redis.py` exactly as in Interfaces and the at-least-once rules of the
  Approach, including the bounded single-pass `recover`, the persistent `XAUTOCLAIM` cursor, recovery on
  the consumer thread (never inside `start()`), the four server-side scripts `ACK`, `COUNT`, `DEAD` and
  `CLAIM_OWN` (every change that touches both the pending list and the count hash goes through one of them),
  and payload-free logs. `kernel` may import `redis` but not
  `modules` or `app`. Redis 7 is assumed (`XAUTOCLAIM` returns deleted ids); the Compose image is
  `redis:7-alpine`.
- **Tests without Redis** (`test_events_redis.py`, run in CI):
  - `test_send_to_unreachable_redis_raises_quickly`: transport on `redis://127.0.0.1:1/0`, `send` raises
    `redis.exceptions.ConnectionError` within 5 s.
  - `test_bus_publish_survives_unreachable_redis`: a fresh `EventBus` with that transport, `publish` returns
    0 and does not raise.
  - `test_consumer_on_unreachable_redis_keeps_running_and_stops`: `start()` returns within 3 s, still
    `running` after 0.5 s, a WARNING logged, `stop(timeout=5)` returns True within 5 s and `running` is
    False; `stop()` on a never-started consumer returns True.
  - `test_unresponsive_server_respects_time_bounds` (audit and red team round 2): a local TCP server on
    `127.0.0.1:<free port>` that accepts connections and never replies (a thread with a listening socket,
    closed in `finally`); a consumer on it with `block_ms=1000`: `start()` returns within 5 s, `stop(timeout=5)`
    returns True within 5 s and the thread has ended; a transport on it: `send` raises
    `redis.exceptions.TimeoutError` within 5 s, and `EventBus.publish` with that transport returns 0 within 5 s.
    Runs without Redis.
  - `test_key_helpers`: `dead_letter_key("s") == "s:dead"`, `failure_count_key("s") == "s:failures"`.
- **Tests with Redis, transport and lifecycle** (`test_events_redis.py`, `@pytest.mark.redis`, each on its
  own `temporary_stream()`, each consumer on a fresh `EventBus()`):
  - `test_round_trip_through_stream`: send an encoded event, `poll_once` dispatches one `Event` equal in every
    field and returns 1; `XPENDING` reports 0.
  - `test_every_group_receives_every_event` (two groups, one event, both deliver it).
  - `test_consumers_in_one_group_share_events`: two consumers in one group, 20 events, all handlers succeed;
    the union of ids seen is exactly the 20 ids, no duplicate.
  - `test_group_sees_only_events_after_creation`: an event sent before `ensure_group` is not delivered, one
    sent right after is.
  - `test_ensure_group_is_idempotent`.
  - `test_missing_group_is_recreated`: `ensure_group`, `DEL` the temporary stream, `poll_once` returns 0 without
    raising, and `XINFO GROUPS` then shows the group.
  - `test_started_consumer_delivers_and_stops`: `start()`, send, handler called within 5 s, `stop()` within
    5 s.
  - `test_stream_is_trimmed`: transport with `maxlen=100`, 1 000 sends, `XLEN` is at most 300 (approximate
    trimming).
- **Tests with Redis, delivery rules** (`test_events_redis_delivery.py`, `@pytest.mark.redis`; reclaim
  tests use `min_idle_ms=100` and sleep 150 ms unless stated):
  - `test_failing_handler_leaves_entry_pending_and_it_is_redelivered` (ruling): a handler raises on its first
    call and succeeds on the second; first `poll_once` returns 0, `XPENDING` shows the entry and the failure
    count field is 1; after the idle threshold, `poll_once` delivers it again with the same id, returns 1,
    `XPENDING` shows 0 and the failure count field is gone.
  - `test_interrupted_recovery_never_dead_letters_an_untouched_entry` (red team round 2, ordered fix): send
    events A then B; a raw `XREADGROUP` as `c1` reads both in one batch and never acknowledges them. Then,
    seven times (more than `max_attempts=3`), a fresh consumer named `c1` runs `recover()` with a handler for
    A that raises a test `BaseException` subclass (an interruption while the first entry is processed; it
    propagates out of `recover`) and a counting handler for B. After each round: B's handler call count is 0,
    B is still pending, the dead-letter stream is empty and the failure-count hash has no field for A or B
    (Redis's own delivery counters have grown past the limit meanwhile, and must not matter). Finally a
    consumer `c1` with normal handlers runs `recover()`: A and B are each handled exactly once, both
    acknowledged, no dead letter.
  - `test_failure_count_write_failure_keeps_entry_pending` (ordered fix): `<stream>:failures` pre-created as a
    plain string key (so `HINCRBY` fails), a handler that always raises, `max_attempts=3`; five polls past the
    idle threshold: the handler runs each time, an ERROR names the entry id, the entry stays pending and the
    dead-letter stream stays empty. Then the test deletes its string key; three more failing polls past the
    threshold dead-letter the entry (only counted failures count).
  - `test_entry_of_stopped_consumer_is_reclaimed_on_next_start` (ruling): a raw `XREADGROUP` as consumer
    `c1` reads an entry and never acknowledges it (a consumer stopped between read and acknowledge); a new
    `RedisStreamConsumer` named `c1` with `min_idle_ms=60_000` handles it after `start()` (recovery on its
    thread, no idle wait) within 5 s; then `stop()`, `XPENDING` shows 0.
  - `test_idle_entry_of_dead_consumer_is_reclaimed_after_threshold` (ruling): a raw read as `dead-1`, never
    acknowledged; consumer `c2` with `min_idle_ms=100`: an immediate `poll_once` (idle below the threshold)
    does not deliver it; after 150 ms `poll_once` delivers it and acknowledges it.
  - `test_reclaim_scans_past_a_long_ineligible_prefix` (audit and red team): `batch=2` (so one `XAUTOCLAIM`
    call examines at most 20 pending entries), `min_idle_ms=500`, `block_ms=10`. Send 40 "prefix" events and
    then one "orphan"; a raw read as `dead-1` takes all 41; sleep 600 ms; then a raw `XCLAIM` of the 40 prefix
    ids to `dead-2` with min-idle 0 (their idle time resets, so they are ineligible, while the orphan is
    eligible). Within 5 consecutive `poll_once` calls (all well under 500 ms) the orphan is delivered and
    acknowledged, and no prefix entry is delivered. Restarting every scan at `0-0` fails this test.
  - `test_recover_makes_one_pass_when_dead_letter_write_fails` (audit and red team): pre-create
    `<stream>:dead` as a plain string key (owned by the test, removed by `temporary_stream`); a raw read as
    `c1` leaves one undecodable entry pending; a consumer named `c1`: `recover()` returns within 2 s, returns
    0, the entry is still pending and no handler was called; and `start()` on a second consumer named `c1`
    returns within 3 s and `stop()` returns True within 5 s.
  - `test_poison_handler_entry_goes_to_dead_letter_after_max_attempts` (ruling): a handler that always
    raises, `max_attempts=3`; polling past the threshold until the entry leaves the pending list: the handler
    is called exactly 3 times (the third counted failure dead-letters it at once), the failure count field
    is removed; the dead-letter stream holds one entry with `reason` mentioning 3 failures,
    `entry` equal to the original id, the group and the raw envelope; `XPENDING` is 0; one more poll after
    the threshold does not call the handler (no longer redelivered).
  - `test_undecodable_entry_goes_to_dead_letter` (ruling): a raw `XADD` of `{"event": "not json"}`; one
    `poll_once`: no handler call, dead-letter entry with `reason` starting `"undecodable"`, `XPENDING` 0.
  - `test_healthy_entries_after_poison_are_handled` (ruling): stream holds an undecodable entry, then an event
    (its own name) whose handler always fails, then two healthy events; one `poll_once` delivers both healthy
    events and acknowledges them although the poison entries are ahead of them.
  - `test_repeated_id_reaches_handler_twice` (ruling: documented, not prevented): the same envelope sent twice
    reaches the handler twice with the same id, and both entries are acknowledged.
  - `test_dead_letter_write_failure_keeps_entry_pending`: `<stream>:dead` pre-created as a plain string key and
    an undecodable entry: `poll_once` does not raise, the entry stays pending, an ERROR names the entry id.
  - `test_recover_reports_entry_removed_before_acknowledgement` (audit round 2): a raw read as `c1`, then
    `XDEL` of that entry (the test created it); a consumer `c1` runs `recover()`: a WARNING carries the entry
    id, no handler is called, `XPENDING` is 0.
  - `test_entry_removed_before_acknowledgement_is_logged`: a raw read as `dead-1`, then `XDEL` of that entry
    (the test created it); after the threshold `poll_once` logs a WARNING with the entry id, does not call
    the handler, and `XPENDING` is 0.
  - `test_recover_skips_entry_acknowledged_elsewhere` (red team final): a raw read as `c1`; then a raw
    `XCLAIM` of that entry to `c2` and a raw `XACK` (another consumer took it over and handled it; the entry
    stays in the stream); a consumer `c1` runs `recover()`: no handler call, no WARNING about a lost entry,
    no dead letter.
  - `test_failure_not_counted_for_entry_taken_over` (red team final): consumer `c1` polls an entry whose
    handler, while running, performs a raw `XCLAIM` of that entry to `c2` and a raw `XACK` (a slow handler
    overtaken by another consumer), then raises; after the poll the failure-count hash has no field for the
    entry, the dead-letter stream is empty and `XPENDING` is 0.
  - `test_count_hash_holds_only_pending_entries` (red team final): one run mixing a successful entry, an entry
    that fails once then succeeds, a poison entry dead-lettered after `max_attempts=2`, an undecodable entry
    and an entry `XDEL`eted while pending (reclaimed past the threshold): at the end `XPENDING` is 0 and
    `HLEN <stream>:failures` is 0.
  - `test_consumer_logs_have_no_payload`: across an undecodable entry, a failing handler and a dead letter,
    `caplog.text` never contains a synthetic marker placed in the payloads.
- **Done when:** `pytest kernel -rs` is green with Redis reachable, the Redis tests skip cleanly (reported
  by `-rs`) with `REDIS_URL=redis://127.0.0.1:1/0`, and `lint-imports` passes.

### U5: Entry-point bus wiring, test isolation, and the cross-process proof

- **Module:** `platform/app`
- **Depends on:** U1, U2, U3, U4
- **Files:** `platform/app/bus.py` (new), `platform/conftest.py`, `platform/app/tests/test_bus.py` (new)
- **Change:** implement `app/bus.py` as in Interfaces; its docstring states that handlers must be subscribed
  before `connect(..., consume=True)` or `start_consumer`, because a consumer acknowledges an event that has
  no handler. In `platform/conftest.py`, next to the existing `setdefault` lines, add
  `os.environ["EVENTS_TRANSPORT"] = "memory"` (plain assignment) with a one-line comment: the suite never
  attaches the global bus to a shared stream; Redis tests build their own transport and pass
  `EVENTS_TRANSPORT=redis` to child processes explicitly.
- **Tests** (`app/tests/test_bus.py`). Child processes: `subprocess` with `[sys.executable, "-u", "-c",
  SCRIPT]`, `cwd=PLATFORM_DIR` (`Path(__file__).resolve().parents[2]`), `env=os.environ | {"REDIS_URL": url,
  "EVENTS_TRANSPORT": "redis", "EVENTS_STREAM": stream}`, a hard timeout of 60 s, killed in `finally`; any
  test that attaches the global bus restores it (`bus.use_transport(None)`) in `finally`.
  - `test_memory_mode_leaves_bus_local`: `connect("api", consume=True, settings=Settings(events_transport=
    "memory"))` returns None and `bus.transport` stays None.
  - `test_consumer_name_is_stable`: `consumer_name("worker")` is the same on two calls and starts with
    `"worker-"`.
  - `test_unreachable_redis_does_not_break_the_process` (no Redis needed): settings on
    `redis://127.0.0.1:1/0`; `connect("api", consume=True, ...)` returns within 5 s, a publish on the global
    bus does not raise, `close()` returns within 5 s, then `bus.transport` is None and the consumer is not
    running; a second `close()` is a no-op.
  - `test_connected_closes_on_error`: the context manager detaches the transport when the body raises.
  - `@pytest.mark.redis test_event_published_in_another_process_reaches_this_one`: the parent creates a group
    on a temporary stream with a consumer on a fresh `EventBus` (subscribed before polling); the child runs
    `from app.bus import connect; connect("cli", consume=False)` then `bus.publish(Event("platform.test_ping",
    {"n": 1, "text": "<Arabic sample>"}, "platform"))` and prints the event id; the parent polls `poll_once`
    until it has the event or 15 s pass, and asserts the id printed by the child, name, source and payload.
  - `@pytest.mark.redis test_subscriber_in_another_process_receives_event_published_here` (readiness
    handshake): the child **first** subscribes a handler on the global bus that prints the received event's
    id, **then** calls `connect("worker", consume=True)`, **then** prints the line `READY`; it exits 0 after
    the first event (exits 1 after 20 s). The parent starts it with `Popen(stdout=PIPE, text=True)`, reads
    lines until `READY` (10 s limit, failing the test otherwise), only then publishes through a
    `RedisStreamTransport` on that stream, waits for the child (30 s) and asserts its next output line is the
    id. No group is pre-created by the parent: the child's `connect` creates it synchronously before `READY`.
- **Done when:** `pytest app/tests/test_bus.py -rs` is green with Redis, the two Redis tests skip cleanly
  without it, and the whole suite `pytest -rs` still passes (proves the conftest isolation).

### U6: Worker wiring and the regression test for the dropped daily alerts

- **Module:** `platform/app`
- **Depends on:** U5
- **Files:** `platform/app/worker.py`, `platform/app/tests/test_worker_events.py` (new)
- **Change:** in `app/worker.py`, keep the Celery app, the beat schedule and both task bodies unchanged
  (the `bus.publish` call at `:31` stays exactly as it is). Add three receivers connected with
  `celery.signals` decorators: `attach_event_transport(**_)` on `worker_init` (calls
  `app.bus.attach_transport()`), `start_event_consumer(**_)` on `worker_ready` (subscribes
  `log_received_event` to `"*"` on the global bus **before** `app.bus.start_consumer("worker")`, keeping the
  consumer in a module global; a second call is a no-op), and `stop_event_consumer(**_)` on `worker_shutdown`
  (stops it, unsubscribes the logger, detaches the transport). `log_received_event(event)` logs at INFO
  `"event received: %s %s from %s"` with name, id and source only, never the payload. Update the module
  docstring (handlers in the worker may see an event twice).
- **Tests** (`app/tests/test_worker_events.py`):
  - `@pytest.mark.redis test_worker_alerts_reach_another_process` (the regression test for #67; it fails on
    the old code because the worker's events never leave its process): the parent creates a group on a
    temporary stream with a consumer on a fresh `EventBus` subscribed to `proc_contracts.alert_raised`; the
    child script imports `app.worker`, fires the real signal
    `celery.signals.worker_init.send(sender=app.worker.celery)` (so the test fails if the receiver is not
    registered), replaces `modules.proc_contracts.contract.list_alerts` with a function returning two
    synthetic stand-ins (a tiny class with `level` and `model_dump(mode=None)` returning `{"lot_id":
    "synthetic-1", "level": "escalation"}` and `{"lot_id": "synthetic-2", "level": "due"}`), runs
    `app.worker.daily_alerts.run()` and prints the summary as JSON. Assert the child's summary is
    `{"alerts": 2, "by_level": {"escalation": 1, "due": 1}}` and the parent receives exactly those two
    payloads, source `proc_contracts`, within 15 s.
  - `test_worker_signals_attach_start_and_stop_the_bus` (no Redis needed; proves the registrations): with
    `monkeypatch.setenv` of `EVENTS_TRANSPORT=redis` and `REDIS_URL=redis://127.0.0.1:1/0` and
    `get_settings.cache_clear()` before and after, send the real signals: after
    `worker_init.send(sender=celery)`, `bus.transport` is a `RedisStreamTransport`; after
    `worker_ready.send(sender=None)` (within 3 s), the module's consumer is running and
    `log_received_event` is subscribed to `"*"`; after `worker_shutdown.send(sender=None)` (within 5 s), the
    consumer is stopped, the logger is unsubscribed and `bus.transport` is None. The test restores the bus in
    `finally` whatever happens.
  - `test_worker_signals_in_memory_mode`: with the session's memory mode, the same three signals leave
    `bus.transport` None, start no consumer, and leave no `"*"` subscriber behind.
  - `test_no_alert_publishes_nothing` (memory mode, in-process, no Redis): `list_alerts` monkeypatched to
    `[]`, a subscriber on the global bus (unsubscribed in `finally`), `daily_alerts.run()` returns
    `{"alerts": 0, "by_level": {}}` and the subscriber saw nothing.
  - `test_received_event_log_has_no_payload` (caplog): the log line contains name, id and source and does not
    contain a payload value such as `"synthetic-1"`.
- **Done when:** `pytest app/tests/test_worker_events.py app/tests/test_entry_points.py -rs` is green with
  Redis, and the Redis test skips cleanly without it.

### U7: API, voice and CLI wiring

- **Module:** `platform/app`
- **Depends on:** U5
- **Files:** `platform/app/api.py`, `platform/app/voice.py`, `platform/app/cli.py`,
  `platform/app/tests/test_entry_point_events.py` (new)
- **Change:** `api.py`: pass a `lifespan` to the existing `FastAPI(...)` call at `:20` that does `with
  connected("api", consume=True): yield`; nothing else in the file changes. `voice.py`: the same with role
  `voice`. `cli.py`: wrap only the last line of `main` (`return args.func(args)`, after `parser.parse_args`)
  in `with connected("cli", consume=False):` so the parsing, exit codes and output of every command are
  unchanged.
- **Tests** (`app/tests/test_entry_point_events.py`):
  - `test_api_lifespan_memory_mode`: `with TestClient(app):` `/health` answers and `bus.transport` is None
    inside and after.
  - `@pytest.mark.redis test_api_lifespan_consumes_and_cleans_up` and the same for `voice`: a fixture sets
    `REDIS_URL`, `EVENTS_TRANSPORT=redis` and a temporary `EVENTS_STREAM` with `monkeypatch.setenv` and calls
    `get_settings.cache_clear()` before and after; a handler for `platform.test_ping` is subscribed on the
    global bus **before** entering the client (unsubscribed in `finally`); inside `with TestClient(app):` it
    receives an event sent by a separate `RedisStreamTransport` within 10 s; after the block `bus.transport`
    is None and the group (`api`, respectively `voice`) exists on the temporary stream with 0 pending.
  - `@pytest.mark.redis test_cli_publishes_to_redis`: same fixture; `modules.proc_contracts.contract.
    record_event` monkeypatched to publish a synthetic `proc_contracts.step_recorded` event on the global bus
    and then raise `EventRejected`; run `cli.main(["record-step", "synthetic-1", "evaluation_report",
    "2026-11-27", "--by", "tester", "--confirm"])` (shape of `app/tests/test_entry_points.py:37`); it returns
    2 as today; a consumer on the temporary stream (group created before the call) receives the synthetic
    event; after `main`, `bus.transport` is None.
- **Done when:** `pytest app -rs` is green with Redis, the Redis tests skip cleanly without it.

### U8: Compose, environment example and README

- **Module:** repository root (ops and docs)
- **Depends on:** U2 (setting names)
- **Files:** `docker-compose.yml`, `.env.example`, `README.md`
- **Change:**
  - `docker-compose.yml`: in the `x-platform` environment add `EVENTS_TRANSPORT: redis`,
    `EVENTS_STREAM: ${EVENTS_STREAM:-afi:events}` and `EVENTS_MAXLEN: ${EVENTS_MAXLEN:-10000}`; give `redis` a
    healthcheck (`redis-cli ping`, interval 5 s, retries 10); switch `api` and `worker` `depends_on.redis` to
    `service_healthy`. Leave every other service, port and default as the base branch has it. No `voice`
    service.
  - `.env.example`: under `# Redis / Celery`, add `EVENTS_TRANSPORT=redis`, `EVENTS_STREAM=afi:events` and
    `EVENTS_MAXLEN=10000` with a French comment (memory = events stay in one process, tests only).
  - `README.md` (French): a short "Bus d'événements" section stating: callers publish and subscribe on
    `kernel.events.bus`, and subscribe before the process starts consuming; with `EVENTS_TRANSPORT=redis`
    events travel on the Redis stream `EVENTS_STREAM`; one consumer group per role (`api`, `worker`,
    `voice`): every role receives every event, one consumer of a role handles it; delivery is at least once:
    an entry is acknowledged after its handlers succeed, a failed or interrupted one is retried, so **a
    handler may see the same `Event.id` twice and must tolerate it**; after 5 attempts in which a handler
    raised (counted in `<EVENTS_STREAM>:failures`; an interruption does not count), or if it cannot be read, an entry goes to `<EVENTS_STREAM>:dead` with its reason; if Redis is unreachable at publish time
    the event is logged (name and id) and lost, the action that published it is not refused; logs never
    carry payloads; **retention limit:** the stream is trimmed to about `EVENTS_MAXLEN` entries, and an entry
    trimmed before a role acknowledged it is lost for that role (logged as a warning when noticed); the test
    suite runs in memory mode and the Redis tests (`-m redis`) need `docker compose up -d redis`, and skip
    otherwise. Add `EVENTS_TRANSPORT`, `EVENTS_STREAM` and `EVENTS_MAXLEN` rows to the variables table next to
    `REDIS_URL` (`:184`), and mention under the worker command (`:78`) that the worker logs each event it
    receives.
- **Tests:** none of its own (no code). Verified by `docker compose config -q` succeeding and by the
  image test run by the dispatching session.
- **Done when:** `docker compose config -q` exits 0 (run by the dispatching session if Docker is not
  available to the unit).

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U3 | No dependency; disjoint files (`events.py` + new test; `config.py` + its test; `testing.py`, new helper test, `pyproject.toml`) |
| 2 | U4, U8 | U4 needs U1's codec and bus and U3's helpers; U8 needs U2's setting names; disjoint files |
| 3 | U5 | Needs U1, U2, U3 and U4 |
| 4 | U6, U7 | Both need U5's `app/bus.py`; disjoint files (`worker.py` vs `api.py`, `voice.py`, `cli.py`) |

## Test strategy

Three points of truth: the ruling, Approach and Interfaces sections (spec), the tests named per unit, and the
code.

- **Runs everywhere, including GitHub CI (no Redis):** the envelope codec and its boundaries (U1), the
  memory-mode semantics kept as they are (the unchanged `test_events_telemetry.py`), the `Delivery` ok and failed counts,
  the transport hook with a fake transport, the settings boundaries (U2), and every "Redis unreachable"
  behaviour (U3, U4, U5): an unreachable URL on port 1 fails fast, so these tests need no service; and the
  worker signal registrations (U6, `test_worker_signals_attach_start_and_stop_the_bus`).
- **Runs where Redis is reachable** (the image-test stage, or locally on the throwaway Redis at
  `redis://localhost:6390/0`): every `@pytest.mark.redis` test, including the at-least-once tests the
  ruling names (U4), the two cross-process proofs of #4 (U5) and the regression test of #67 (U6). They skip,
  reported by `-rs`, when Redis is absent, which is the GitHub CI case: the gap is covered by the image test,
  which must report them as passed, not skipped.
- **Ruling to test map:** handler raises -> pending and redelivered
  (`test_failing_handler_leaves_entry_pending_and_it_is_redelivered`); stopped between read and
  acknowledge -> reclaimed on next start (`test_entry_of_stopped_consumer_is_reclaimed_on_next_start`, plus
  the dead-consumer threshold test and its below-threshold boundary); poison -> dead letter with reason, not
  redelivered (`test_poison_handler_entry_goes_to_dead_letter_after_max_attempts`,
  `test_undecodable_entry_goes_to_dead_letter`); healthy entries after poison still handled
  (`test_healthy_entries_after_poison_are_handled`); repeated id reaches the handler twice
  (`test_repeated_id_reaches_handler_twice`); publisher logs name and id only
  (`test_failing_transport_is_logged_not_raised`); retention limit
  (`test_entry_removed_before_acknowledgement_is_logged`, `test_stream_is_trimmed`); default transport
  (U2 defaults test, U5 conftest isolation by the full suite).
- **Round 1 findings to test map:** bounded recovery
  (`test_recover_makes_one_pass_when_dead_letter_write_fails`); reclaim cursor
  (`test_reclaim_scans_past_a_long_ineligible_prefix`); payload-free logs
  (`test_handler_failure_log_has_no_payload`, `test_failing_transport_is_logged_not_raised`,
  `test_consumer_logs_have_no_payload`, `test_received_event_log_has_no_payload`); subscription race (the
  `READY` handshake in `test_subscriber_in_another_process_receives_event_published_here`); signal
  registrations (`test_worker_signals_attach_start_and_stop_the_bus` and the regression child firing
  `worker_init`).
- **Round 2 findings to test map:** claims mistaken for failures
  (`test_interrupted_recovery_never_dead_letters_an_untouched_entry`,
  `test_failure_count_write_failure_keeps_entry_pending`, `test_deliver_lets_base_exceptions_through`); time
  bounds against a server that accepts and never answers (`test_unresponsive_server_respects_time_bounds`,
  no Redis needed); retention warning during recovery (`test_recover_reports_entry_removed_before_acknowledgement`).
- **Boundaries:** `max_attempts=3` means exactly 3 counted handler failures, then the dead letter; any
  number of claims or interruptions without a counted failure never dead-letters; an entry idle just
  below `min_idle_ms` is not reclaimed, one past it is; `EVENTS_MAXLEN` 0 rejected, 1 accepted.
- **Regression proof for #67:** `test_worker_alerts_reach_another_process` drives the real task body and the
  real worker wiring (the child fires Celery's `worker_init` signal) in a child process; on the base branch the alerts stay in the child's in-process bus and
  the parent receives nothing (the test fails; it also cannot import the new names).
- **Isolation:** every Redis test uses its own `afi_test:events:<uuid>` key (and its `:dead` and `:failures`
  keys) and deletes only those; no `FLUSHDB`, `FLUSHALL` or pattern deletes; consumers in tests run on fresh `EventBus()`
  instances except where the entry-point wiring itself is under test, and those restore the global bus in
  `finally`.
- No test needs AFI's data. The existing `afi_data` test of the daily alerts keeps working in memory mode.

Commands, from `platform/`: `lint-imports`; `pytest -rs`; `REDIS_URL=redis://localhost:6390/0 pytest -m redis
-rs` (must show zero skips there).

## Edge cases

- Payload not JSON-serialisable (a `datetime`, a `set`), NaN or infinity: `publish` raises before any
  delivery, in both modes, so the defect shows in tests.
- `Event.at` naive: rejected at encode; an envelope with a naive `at` is rejected at decode (dead letter).
- Tuples in a payload come back as lists and non-string keys as strings on the Redis side: callers already
  pass `model_dump(mode="json")`, which produces neither; documented in the docstring.
- An undecodable or future-version entry (`v` = 2): dead letter with reason, acknowledged; the next entries
  are delivered.
- One of several handlers raises: the entry stays pending; on redelivery **all** handlers of that event run
  again, so the successful ones see a repeat (ruling 2).
- No handler for an event in a role: acknowledged at once (nothing failed).
- A handler slower than `min_idle_ms`: another consumer of the role may reclaim and handle the entry too (a
  repeat, allowed).
- The dead-letter write fails: the original entry is not acknowledged and will be reclaimed after
  `min_idle_ms`; startup recovery visits it once and moves on, so it never blocks startup or loops.
- Recovery interrupted repeatedly while the first of several claimed entries is processed: Redis's delivery
  counters grow, no failure is counted, nothing is dead-lettered, every entry is eventually handled.
- The failure-count write fails: the entry stays pending and is retried; it is never dead-lettered on an
  uncounted failure.
- A crash or lost connection between acknowledging and removing a count: impossible to split, both happen in
  one script (`ACK`, `DEAD`); if the reply is lost, the work was either fully done or not done (then the
  entry is reclaimed and handled again, an allowed repeat).
- A slow handler overtaken by another consumer that acknowledges the entry: the slow consumer's later
  failure is not counted (`COUNT` checks ownership), and its acknowledgement is a no-op.
- During recovery, an entry listed as own-pending but acknowledged elsewhere before the claim: skipped
  silently, not reported as lost.
- Redis accepts the connection but never answers: every command times out within 2 s (reads within
  `block_ms / 1000 + 2` s); startup stays under 5 s and shutdown under its timeout unless a handler is running.
- A handler still running at shutdown: `stop` returns False after its timeout and logs it; the daemon thread
  finishes that entry and stops.
- More pending entries than one `XAUTOCLAIM` call examines (10 × `batch`), with an ineligible prefix: the
  kept cursor reaches the eligible entries behind it within one sweep.
- A handler whose exception message or `repr` contains payload values: the log line carries only the
  exception class, the handler's qualified name and the raising file and line.
- An event published before a process has subscribed its handler and started consuming: delivered to the
  group, acknowledged with no handler (nothing failed). The rule is to subscribe first; tests use a
  readiness handshake.
- Redis down at publish: logged at ERROR with name and id, the caller continues; down at consumer start or
  during the loop: warnings, backoff up to 30 s, then ensure group and recover again; clean stop.
- Stream or group deleted while running: the consumer recreates the group on `NOGROUP`.
- A group created after events were published does not replay them (`$`); a restarted process keeps its
  group's position and recovers its own pending entries (same consumer name).
- Two replicas of one role: each new entry delivered to one of them; a dead replica's pending entries are
  reclaimed by the other after `min_idle_ms`.
- Trimming at about `EVENTS_MAXLEN`: an entry trimmed before a role acknowledged it is lost for that role;
  when it was pending, `XAUTOCLAIM` reports it and the consumer logs it (stated limit, ruling 4).
- Zero alerts: the daily task publishes nothing and returns `{"alerts": 0, "by_level": {}}`.
- Celery prefork: the transport attached in `worker_init` is inherited by the children; redis-py detects
  the new pid and opens fresh connections.
- Two processes of one role on one host (for example `uvicorn --workers 2`) share a consumer name; both may
  handle the same recovered entries at start (a repeat, allowed); documented.

## Project rules

- **Numbers from code.** Not touched: the bus moves facts computed elsewhere; no deadline, penalty or score
  is produced or changed here.
- **Humans decide (BF18).** Unchanged: no handler sends anything outside; the worker's only handler logs the
  event name, id and source. Notifying people stays a human decision, as the task docstring already says.
- **Data protection.** No model call is added. Payloads go to the platform's own Redis (stream and dead-letter
  stream), the same trust zone as its PostgreSQL; logs carry names and ids, never payloads. Test fixtures are
  synthetic.
- **Citations, languages.** Not touched: no legal text, no user-facing screen; the README section is in
  French as the convention requires.
- **Module boundaries.** The Redis code lives in `kernel` (external import only); wiring lives in `app`;
  modules keep importing only `kernel.events`, so `lint-imports` is unaffected.
- **No secret in the repo.** `EVENTS_*` are not secrets; `REDIS_URL` stays in `.env`.

## Interaction surface

- **Publishers:** `modules/proc_contracts/service.py:132` and `app/worker.py:31` keep their call unchanged.
  `service.py` is not edited (it is also changed by the open pull request #80; no overlap).
- **Subscribers:** none in production before this change; tests that subscribe on the global bus
  (`modules/proc_contracts/tests/test_events.py:28-35`, `app/tests/test_entry_points.py:19-32`) keep working
  because the suite is forced to memory mode (U5).
- **`Event` model:** gains a trailing `id` field with a default; positional constructions
  (`kernel/tests/test_events_telemetry.py`, both publishers) are unaffected. `publish` now raises on a
  non-JSON payload; both production payloads are `model_dump(mode="json")`.
- **Settings:** three new fields; `kernel/tests/test_config.py:48` updated in U2. Nothing else enumerates the
  settings fields.
- **Entry points:** `app/api.py` gains a lifespan (existing tests build `TestClient(app)` without `with`, see
  `app/tests/test_api.py:9`, so no lifespan runs there); `app/voice.py` the same
  (`app/tests/test_entry_points.py` voice health test unaffected); `app/cli.py` keeps its exit codes and
  output; `app/worker.py` gains signal receivers only.
- **Redis keys:** `afi:events`, `afi:events:dead` and the hash `afi:events:failures` in the running stack,
  next to Celery's keys on the same database; tests use `afi_test:events:<uuid>` and its `:dead` and
  `:failures` keys only.
- **Compose:** `api` and `worker` now wait for a healthy Redis; nothing else changes. No `voice` service
  exists to wire.
- **Routes, tables, screens, roles:** none changed. No migration.
- **Other open pull requests:** #80 (proc_rules, proc_importers, proc_contracts contract and service) and #81
  (`kernel/data_levels.py`, contracts of inference, guards, identity, audit) share no file with this plan.
  #82 is the base.

## Risks and open questions

- Settled by the ruling: delivery semantics (at least once with dead letters), repeats (allowed, no
  deduplication store), publisher behaviour when Redis is down (log name and id, continue, no outbox),
  retention (approximate, configurable, stated limit), default transport (`redis` in the stack, `memory` in
  tests).
- Non-blocking: the dead-letter stream has no reader or replay command; inspecting it is
  `redis-cli XRANGE afi:events:dead - +`. A replay tool is a later issue if needed.
- Non-blocking: `max_attempts` (5) and `min_idle_ms` (60 s) are code constants, not settings, per "a small
  fixed number"; the constructor accepts them for tests.
- Open blocker issues: none listed on #4. #82 is unmerged; this branch is stacked on it and its pull
  request targets it.
- No `BLOCKING` question.

## Verification

1. Quality gates from `platform/`: `lint-imports`; `pytest -rs` (Redis tests skipped without Redis);
   `REDIS_URL=redis://localhost:6390/0 pytest -m redis -rs` with zero skips.
2. Real path: `docker compose up -d --build`; then
   `docker compose exec worker celery -A app.worker call proc_contracts.daily_alerts`; `docker compose logs
   worker` shows one `event received: proc_contracts.alert_raised ...` line per alert (consumed by the
   worker's own group, which proves the round trip through Redis), and
   `docker compose exec redis redis-cli XINFO GROUPS afi:events` shows the groups `api` and `worker` with
   `pending` 0 and `entries-read` advancing; `XLEN afi:events:dead` is 0. Without AFI's data mounted the task
   publishes zero alerts; the cross-process tests are then the proof.
3. Regression signal after merge: the `worker` group missing from `XINFO GROUPS`, `pending` growing, entries
   in `afi:events:dead`, or `event not sent` errors in the API or worker logs.

## Out of scope

- Real handlers (notifications, stored alerts, insights capture): later issues subscribe through this bus.
- A deduplication store, an outbox, a dead-letter replay tool.
- A `voice` Compose service and images (S1-12).
- Redis in GitHub CI (the image test covers the Redis tests).
- Server-sent events or WebSocket push of events to screens.

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`, on the plan as of commit 0dbcd7e (which already carried the
decision-maker's ruling on delivery semantics).

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** DO NOT IMPLEMENT
- **Raised and fixed:**
  - *Reclaim cursor discarded* (red team blocker, audit major): every poll restarted `XAUTOCLAIM` at `0-0`,
    and Redis examines at most 10 × COUNT pending entries per call, so an ineligible prefix (for example
    entries whose dead-letter write keeps failing) could hide an eligible orphan forever. The consumer now
    keeps the cursor `XAUTOCLAIM` returns and resumes from it, back to `0-0` only after a full sweep. New
    test `test_reclaim_scans_past_a_long_ineligible_prefix`, which fails on the old design.
  - *Startup recovery unbounded and synchronous* (audit major, red team major): `recover()` looped "until
    none is left" with min-idle 0 while failed dead-letter writes keep entries pending, and `start()` ran it
    synchronously, so the API startup or the worker's ready callback could hang. Recovery is now one bounded
    pass with an exclusive cursor (each entry visited at most once, ends at the first empty page), and it
    runs on the consumer thread; `start()` only ensures the group, bounded by the 2 s connect timeout. New
    test `test_recover_makes_one_pass_when_dead_letter_write_fails` (recover returns in 2 s, start in 3 s).
  - *Payload-free logging was false* (red team major): the kept `log.exception(... %r)` at `events.py:48`
    writes exception messages, traceback text and handler reprs, which can carry payload values. It is
    replaced by a record with name, id, handler qualified name, exception class and raising file and line,
    no `exc_info`; decode errors name the defect, never a value; the transport-failure log carries the
    exception class only. New tests `test_handler_failure_log_has_no_payload`,
    `test_consumer_logs_have_no_payload`, and a marker check in `test_failing_transport_is_logged_not_raised`
    and `test_decode_rejects`.
  - *Subscription race in the cross-process proof* (audit major, red team major): the child connected (and
    so could consume and acknowledge with no handler) before subscribing, and the parent published without
    a handshake. The child now subscribes, then connects, then prints `READY`; the parent publishes only
    after reading `READY`. The rule "subscribe before consuming" is now stated in the Approach, `app/bus.py`
    docstring and README, and the API/voice lifespan tests subscribe before entering the client.
  - *Worker signal registrations untested* (audit major): the regression child now fires the real
    `worker_init` signal instead of calling the receiver, and the new
    `test_worker_signals_attach_start_and_stop_the_bus` sends `worker_init`, `worker_ready` and
    `worker_shutdown` against an unreachable Redis (runs in CI) and checks transport, consumer and logger at
    each step, so a missing `.connect` fails it.
  - *U3 over the file budget with its optional split* (audit minor): the old U3 is split. The Redis test
    helpers and marker are now U3 (three files, no dependency, wave 1); the transport and consumer are U4
    with the delivery tests in their own file from the start (three files). Units renumbered: app wiring
    U5, worker U6, API/voice/CLI U7, Compose and docs U8. Waves: U1, U2, U3 / U4, U8 / U5 / U6, U7.
- **Raised and rejected:** none. Every finding was a real defect in the plan.
- **Could not be checked:** the Codex sandbox could not reach Redis, so the `XAUTOCLAIM` scan limit and
  cursor behaviour were checked against the Redis documentation, not a live server; the new prefix test is
  what proves it on the implementers' Redis (`redis://localhost:6390/0`).

Round 2, Codex `gpt-6.1-sol` at effort `max`, on commit 0f32965, followed by the decision-maker's ordered fix
for the red team blocker.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** DO NOT IMPLEMENT (one blocker)
- **Raised and fixed:**
  - *Claims mistaken for handler failures* (red team blocker; fix ordered by the decision-maker): the plan
    dead-lettered on Redis's delivery counter, which `XCLAIM`/`XAUTOCLAIM` increment before any handler
    runs, so repeatedly interrupted recovery could dead-letter and acknowledge an entry whose handlers never
    ran. Redis's counter is no longer used at all. A failure count lives in the hash `<stream>:failures`
    (field `<group>:<entry id>`), incremented only after `deliver` reports a handler raised, removed on
    acknowledgement, dead letter or deletion, and deleted by `temporary_stream`; the entry is dead-lettered
    when that count reaches `max_attempts`. `deliver` catches `Exception` only, so an interruption counts
    nothing. A failed count write leaves the entry pending, retried, never dead-lettered. Undecodable entries
    are still dead-lettered at once. New tests `test_interrupted_recovery_never_dead_letters_an_untouched_entry`
    (the red team's scenario: two entries read in one batch, recovery interrupted seven times while the
    first is processed), `test_failure_count_write_failure_keeps_entry_pending`,
    `test_deliver_lets_base_exceptions_through`; the redelivery and poison tests now check the count field.
  - *Lifecycle time bounds conflicted* (audit major, red team major): one client with a 6 s read timeout
    could exceed the promised startup bound and outlive the shutdown join when Redis accepts TCP but never
    answers. The consumer now has a control client (2 s command timeout) and a read client
    (`block_ms / 1000 + 2` s, used only by the blocking read); the plan states the bounds (start within 5 s;
    stop within its timeout, thread ended within 3 s unless a handler is running, in which case `stop`
    returns False and logs it). New test `test_unresponsive_server_respects_time_bounds` against a local
    socket that accepts and never replies, which runs without Redis, also covering `publish`.
  - *Recovery could hide retention losses* (audit minor): Redis 7 `XCLAIM` silently drops pending ids whose
    entries were deleted. Recovery now compares the ids `XPENDING` listed with those `XCLAIM` returned and
    logs the missing ones at WARNING (and removes their counts). New test
    `test_recover_reports_entry_removed_before_acknowledgement`.
- **Raised and rejected:** none.
- **Could not be checked:** as in round 1, Codex could not reach Redis; the claim-count behaviour of
  `XCLAIM`/`XAUTOCLAIM` and the silent drop by `XCLAIM` are taken from the Redis 7 documentation and are
  proven by the new tests on the implementers' Redis (`redis://localhost:6390/0`).
- **Unit and wave impact:** none. All changes fall inside existing units: U1 (`deliver` catches `Exception`
  only, one test), U3 (`temporary_stream` also deletes `:failures`), U4 (counting, two clients, recovery
  warnings, four new tests), U5 (startup bound 5 s in one test), U8 (README wording). File lists and
  waves are unchanged.

Final round, Codex `gpt-6.1-sol` at effort `max`, on commit 3f0541c. No further audit; the decision-maker
approved the plan with these two fixes.

- **Audit verdict:** SOUND (no findings)
- **Red team verdict:** SOUND WITH FIXES (no blocker)
- **Raised and fixed:**
  - *Failure counts could leak permanently* (red team major): `XACK` then `HDEL` as two commands could leave
    a count behind after the entry left the pending list, where no recovery path would ever find it. Every
    write touching both the pending list and the count hash is now one atomic Lua script (`ACK`, `DEAD`,
    `COUNT`, `CLAIM_OWN`); `COUNT` also refuses to create a count for an entry no longer pending to the
    counting consumer, which closes the second way to orphan a field (a slow handler overtaken by another
    consumer). The plan states the invariant that bounds the hash. New tests
    `test_failure_not_counted_for_entry_taken_over` and `test_count_hash_holds_only_pending_entries`.
  - *Recovery could falsely report retention loss* (red team minor): an id listed by `XPENDING` but not
    returned by `XCLAIM` may simply have been acknowledged by another consumer in between. Recovery now hands
    each page to the `CLAIM_OWN` script, which re-checks ownership and stream presence atomically and reports
    as gone only an entry still pending to this consumer and absent from the stream. New test
    `test_recover_skips_entry_acknowledged_elsewhere`; `test_recover_reports_entry_removed_before_acknowledgement`
    keeps covering the true loss.
- **Raised and rejected:** none.
- **Could not be checked:** a crash in the middle of a script cannot be simulated from a test; atomicity
  rests on Redis's guarantee that a script runs entirely or not at all, and the tests check the observable
  invariant (no count without a pending entry) after every path.
- **Unit and wave impact:** none. All changes fall inside U4 (scripts, three new tests). File lists and waves
  are unchanged.
