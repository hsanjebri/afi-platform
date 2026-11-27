# Event bus over Redis across api, worker and voice

- **Issue:** #4 (folds in #67: events published by the worker never reach the API process)
- **Status:** Draft (awaiting the Codex audit and red team)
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
own consumer group, so every role receives every event and, inside one role, each event is handled once.
Tests and single-process tools keep the in-memory mode.

Done when (from #4 and #67): an event published in one process is received by a subscriber in another, and
a subscriber in another process receives the worker's daily alert events, each proven by a test that spawns
a second process. The repository is public: every fixture is synthetic (`"synthetic-1"` style ids), never a
row from `data/`.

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
  `modules/proc_contracts/adapters/http.py:42` and the CLI `app/cli.py:45-46` (`_record_step`).

Subscribers: none in production. Only tests subscribe: `kernel/tests/test_events_telemetry.py:6,14` (own
`EventBus()` instances), `modules/proc_contracts/tests/test_events.py:28-35` (global bus, step_recorded),
`app/tests/test_entry_points.py:19-32` (global bus, alert_raised, marked `afi_data`, skipped in CI).

Entry points:

- `platform/app/worker.py:11` `Celery("afi_platform", broker=redis_url, backend=redis_url)`; `:13-15` beat
  schedule `rassed-daily-alerts` at 07:00; no Celery signal hooks; run as `celery -A app.worker worker -B`
  (`docker-compose.yml:61`).
- `platform/app/api.py:20` plain `FastAPI(...)`, no lifespan, no startup hook.
- `platform/app/voice.py` stub FastAPI app with only `GET /health`.
- `platform/app/cli.py:57` `main(argv)`; `_record_step` (`:45`) calls `record_event`.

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
`redis` `:33-36` has no healthcheck; `api` `:46-55` and `worker` `:59-68` depend on redis with
`service_started` (`:53`, `:66`); no `voice` service. `.env.example:11-12` has only `REDIS_URL`.
README: `:27` lists the bus under `kernel/`, `:78` worker command, `:184` env table row for `REDIS_URL`; no
section on the event bus.

**What does not exist**

- No cross-process transport, no Redis client code anywhere in `platform/` (Redis is only the Celery broker).
- No event id, no envelope, no encoding or decoding of `Event`.
- No consumer loop in any process, no Celery signal hook, no FastAPI lifespan.
- No production subscriber at all.
- No settings for the transport or the stream name.
- No Redis test helper (`redis_available`, unique stream names), no `redis` pytest marker, no Redis in CI.
- No `voice` service in Compose (out of scope here: S1-12).

## Approach

**Transport behind the existing bus.** `EventBus` keeps `subscribe`, `unsubscribe` and `publish`, and gains:

- `dispatch(event) -> int`: the current local delivery loop, moved out of `publish` unchanged.
- `use_transport(transport | None)` and a read-only `transport` property.
- `publish(event)`: first encodes the event to its JSON envelope (this also validates that the payload is
  JSON-serialisable, in both modes, so a bad payload fails in tests rather than in production). With no
  transport (the default, "memory" mode) it returns `dispatch(event)` exactly as today. With a transport it
  sends the envelope and runs **no** local handler: handlers run in consumers. It then returns `0` (handlers
  run now). A send failure is logged at ERROR with the event name and id and is **not** raised: the two
  existing events are derivable from stored state (alerts are recomputed by `list_alerts`, a recorded step
  is in the database), and a step a person confirmed must not fail because Redis is down.

**Redis Streams, one consumer group per role.** One stream (default key `afi:events`, setting
`EVENTS_STREAM`). Publishing is `XADD <stream> MAXLEN ~ 10000 * event <envelope>`. Each long-running
process runs a consumer thread in the group named after its role (`api`, `worker`, `voice`), consumer name
`<role>-<hostname>-<pid>`. Groups give fan-out across roles (every role sees every event) and competing
consumers inside a role (each event handled once by one `worker`, however many replicas), which is exactly
"handlers run in worker". A group is created with `$` and `MKSTREAM`: it sees events published after it
exists, never history. The consumer reads `>` with `BLOCK`, decodes each entry, calls `bus.dispatch`, and
`XACK`s every entry it read, including one it could not decode (logged, so a poison entry never blocks the
stream). Delivery is at most once on a crash (no pending-entry recovery); handlers receive `Event.id` for
any later deduplication.

Rejected: Redis pub/sub (an event published while a process is restarting is lost, and every replica of a
role would handle it); delivering locally and remotely at once (a second replica of the same role handles
the event twice); Celery tasks as the transport (no fan-out to the API, which is what #67 asks).

**Mode selection.** New settings `events_transport: Literal["memory", "redis"] = "redis"` (env
`EVENTS_TRANSPORT`) and `events_stream: str = "afi:events"` (env `EVENTS_STREAM`, non-empty). Default
`redis`, so a deployed entry point is correct without extra configuration (the bug #67 cannot come back by
omission). The test session forces `memory` in `platform/conftest.py` (a plain assignment, not
`setdefault`, so neither a developer's `.env` nor the image-test containers' `EVENTS_TRANSPORT=redis` can make
the suite attach to the shared stream). Redis tests build their transport and consumer explicitly on a
unique stream; child processes get `EVENTS_TRANSPORT=redis` explicitly in their `env`.

**Wiring in the entry points** (new `platform/app/bus.py`, the only place that reads the settings for the
bus): `api` and `voice` connect in a FastAPI lifespan (attach transport, start consumer, stop and detach on
shutdown); `worker` attaches the transport on Celery `worker_init` (prefork children inherit it; redis-py
resets its connection pool after a fork), starts the consumer on `worker_ready` in the main process with a
`"*"` handler that logs each received event's name, id and source (never the payload), and stops it on
`worker_shutdown`; the `cli` attaches the transport for the duration of `main` without a consumer, so a
step recorded from the command line reaches the worker and the API.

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

class EventDecodeError(ValueError): ...

def encode_event(event: Event) -> str
    # json.dumps({"v": 1, "id", "name", "source", "at": at.isoformat(), "payload"},
    #            ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    # raises TypeError for a non-JSON payload, ValueError for NaN/inf or a naive `at`
def decode_event(data: str | bytes) -> Event
    # raises EventDecodeError: invalid JSON, not an object, missing or wrongly typed key,
    # v != 1, empty name, payload not an object, unparsable or naive `at`

class Transport(Protocol):
    def send(self, envelope: str) -> None: ...

class EventBus:
    subscribe(name, handler) / unsubscribe(name, handler)      # unchanged
    def dispatch(self, event: Event) -> int                     # old publish body
    def use_transport(self, transport: Transport | None) -> None
    @property
    def transport(self) -> Transport | None
    def publish(self, event: Event) -> int                      # see Approach
```

`platform/kernel/events_redis.py` (U3):

```python
DEFAULT_MAXLEN = 10_000

class RedisStreamTransport:          # implements Transport
    def __init__(self, url: str, stream: str, *, maxlen: int = DEFAULT_MAXLEN, client=None)
        # client default: redis.Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)
    def send(self, envelope: str) -> None   # XADD stream MAXLEN ~ maxlen * {"event": envelope}; errors propagate

class RedisStreamConsumer:
    def __init__(self, url: str, stream: str, group: str, consumer: str, bus: EventBus, *,
                 block_ms: int = 1000, batch: int = 100, client=None)
        # client default: from_url(url, socket_connect_timeout=2, socket_timeout=block_ms / 1000 + 5)
    def ensure_group(self) -> None      # XGROUP CREATE stream group $ MKSTREAM; BUSYGROUP is success
    def poll_once(self, block_ms: int | None = None) -> int
        # XREADGROUP group consumer COUNT batch BLOCK block_ms STREAMS stream >
        # each entry: decode_event (on EventDecodeError: log ERROR with the entry id), bus.dispatch,
        # then XACK every entry read. Returns the number of events dispatched.
        # A NOGROUP error (stream or group deleted): ensure_group() and return 0.
    def start(self) -> None   # best-effort ensure_group() synchronously (logged on failure), then a daemon
                              # thread loops poll_once until stopped; redis ConnectionError/TimeoutError:
                              # log WARNING, sleep with backoff 1 s doubling to 30 s (interruptible by
                              # stop), retry ensure_group. Calling start twice is a no-op.
    def stop(self, timeout: float = 5.0) -> None   # signal, join; safe if never started
    @property
    def running(self) -> bool
```

`platform/kernel/testing.py` (U3, additions only):

```python
def redis_available(url: str | None = None, timeout: float = 0.5) -> bool   # PING; False on any Exception
@contextmanager
def temporary_stream(url: str | None = None) -> Iterator[str]
    # yields "afi_test:events:<uuid4 hex>"; finally DEL exactly that key (never FLUSHDB/FLUSHALL, never a
    # pattern delete); url defaults to get_settings().redis_url
```

`platform/app/bus.py` (U4):

```python
@dataclass
class BusConnection:
    consumer: RedisStreamConsumer | None
    def close(self) -> None   # stop the consumer (if any), then bus.use_transport(None); idempotent

def attach_transport(settings: Settings | None = None) -> bool
    # memory mode: return False and leave the bus untouched; redis mode: attach a RedisStreamTransport
    # on settings.redis_url / settings.events_stream to kernel.events.bus, return True
def start_consumer(group: str, settings: Settings | None = None) -> RedisStreamConsumer | None
    # memory mode: None; redis mode: RedisStreamConsumer(..., group, f"{group}-{hostname}-{pid}", bus), started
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

Every unit runs from `platform/` with the environment the dispatching session provides. No unit installs
anything or starts a service. Tests that need Redis carry `@pytest.mark.redis`, call a local
`_skip_without_redis()` (`if not redis_available(): pytest.skip("Redis not reachable (docker compose up -d
redis)")`) as their first line, use `temporary_stream()` for every stream they touch, and never delete a key
they did not create. Redis URL in tests: `get_settings().redis_url` (that is `REDIS_URL` in the image-test
containers; the dispatching session passes `REDIS_URL` locally). Every fixture is synthetic.

### U1: Event envelope, transport hook and dispatch in the kernel bus

- **Module:** `platform/kernel`
- **Depends on:** none
- **Files:** `platform/kernel/events.py`, `platform/kernel/tests/test_events_codec.py` (new). Must not edit
  `platform/kernel/tests/test_events_telemetry.py`, which must stay green unchanged.
- **Change:** implement the `kernel/events.py` interface above. Add `id` as the last `Event` field. Move the
  delivery loop of `publish` into `dispatch` without changing its semantics (exact name first, then `"*"`,
  each failure logged with `log.exception` and skipped, return the success count). `publish` encodes first
  (raising on a bad payload or naive `at` before anything is delivered or sent), then dispatches (no
  transport) or sends and returns 0 (transport); a transport exception is caught and logged at ERROR as
  `"event not sent: %s %s"` with name and id. Rewrite the module docstring: two modes, handlers run in the
  consumers of each role when a transport is attached, `publish` never raises on transport failure. No
  `redis` import in this file.
- **Tests** (`kernel/tests/test_events_codec.py`, all run without Redis):
  - `test_round_trip_preserves_every_field`: id, name, source, `at` with a non-UTC offset (`+01:00`), and a
    payload with nested dict, list, `None`, bool, int, float and Arabic text.
  - `test_events_get_distinct_ids` and `test_positional_construction_still_works` (`Event(name, payload,
    source)`).
  - `test_encode_rejects_non_json_payload` parametrised: a `datetime`, a `set`, `float("nan")`,
    `float("inf")`; and `test_encode_rejects_naive_at`.
  - `test_decode_rejects` parametrised: invalid JSON, a JSON list, missing `v`, `v` = 2, missing `name`, empty
    `name`, payload a list, `at` unparsable, `at` naive, `id` not a string; each raises `EventDecodeError`.
  - `test_decode_accepts_bytes`.
  - `test_publish_rejects_bad_payload_before_delivery`: memory mode, a subscriber, a `set` in the payload:
    raises, subscriber not called.
  - `test_dispatch_keeps_order_and_counts`: exact before wildcard, a failing handler skipped and not counted.
  - `test_publish_with_transport_sends_envelope_and_runs_no_handler`: fake transport recording envelopes;
    one envelope equal to `encode_event(event)`, local subscriber not called, return 0.
  - `test_failing_transport_is_logged_not_raised` (caplog: ERROR record containing the name and the id; return
    0) and `test_detaching_transport_restores_local_delivery`.
- **Done when:** `pytest kernel/tests/test_events_codec.py kernel/tests/test_events_telemetry.py
  modules/proc_contracts/tests/test_events.py -rs` is green and `lint-imports` passes.

### U2: Event bus settings

- **Module:** `platform/kernel`
- **Depends on:** none
- **Files:** `platform/kernel/config.py`, `platform/kernel/tests/test_config.py`
- **Change:** add to `Settings` (after `redis_url`) `events_transport: Literal["memory", "redis"] =
  "redis"` and `events_stream: str = Field("afi:events", min_length=1)`, read from `EVENTS_TRANSPORT` and
  `EVENTS_STREAM` (no prefix, no legacy alias). In the test file: add `EVENTS_TRANSPORT` and `EVENTS_STREAM`
  to the names `_isolate` deletes, and update the pinned field set at `:48` to include both.
- **Tests** (`kernel/tests/test_config.py`): `test_event_settings_defaults` (`redis`, `afi:events` with an
  isolated environment); `test_event_settings_from_env` (`memory`, a custom stream);
  `test_event_transport_rejects_unknown` parametrised `"kafka"`, `""`, `"REDIS"` -> `ValidationError`;
  `test_event_stream_rejects_empty`.
- **Done when:** `pytest kernel/tests/test_config.py -rs` is green.

### U3: Redis Streams transport, consumer and Redis test helpers

- **Module:** `platform/kernel`
- **Depends on:** U1 (imports `Event`, `EventBus`, `encode_event`, `decode_event`, `EventDecodeError`)
- **Files:** `platform/kernel/events_redis.py` (new), `platform/kernel/testing.py` (additions only, keep
  every existing helper unchanged), `platform/kernel/tests/test_events_redis.py` (new),
  `platform/kernel/tests/test_testing_redis.py` (new), `platform/pyproject.toml` (add the marker
  `"redis: needs a running Redis (docker compose up -d redis)"` to `markers`; nothing else).
- **Change:** implement `kernel/events_redis.py` and the two `kernel/testing.py` helpers exactly as in
  Interfaces. `kernel` may import `redis` but not `modules` or `app`.
- **Tests without Redis** (run in CI):
  - `test_events_redis.py::test_send_to_unreachable_redis_raises_quickly`: transport on
    `redis://127.0.0.1:1/0`, `send` raises `redis.exceptions.ConnectionError` within 5 s.
  - `::test_bus_publish_survives_unreachable_redis`: a fresh `EventBus` with that transport, `publish` returns
    0 and does not raise.
  - `::test_consumer_on_unreachable_redis_keeps_running_and_stops`: `start()`, still `running` after 0.5 s,
    a WARNING logged, `stop(timeout=5)` returns within 5 s and `running` is False; `stop()` on a never-started
    consumer is a no-op.
  - `test_testing_redis.py::test_redis_available_false_on_unreachable` and
    `::test_temporary_stream_names_are_unique`.
- **Tests with Redis** (`@pytest.mark.redis`, each on its own `temporary_stream()`, each consumer on a fresh
  `EventBus()`, never the global `bus`):
  - `test_round_trip_through_stream`: send an encoded event, `poll_once` dispatches one `Event` equal in every
    field.
  - `test_every_group_receives_every_event` (two groups, one event, both dispatch it).
  - `test_consumers_in_one_group_share_events`: two consumers in one group, 20 events; the union of ids seen
    is exactly the 20 ids, no duplicate.
  - `test_group_sees_only_events_after_creation`: an event sent before `ensure_group` is not delivered, one
    sent right after is.
  - `test_ensure_group_is_idempotent`.
  - `test_undecodable_entry_is_acked_and_skipped`: a raw `XADD` of `{"event": "not json"}` then a valid event;
    `poll_once` returns 1, the valid event is dispatched, `XPENDING` reports 0 pending, an ERROR is logged.
  - `test_failing_handler_does_not_block_the_stream`: one raising handler and one good handler; good handler
    called, entry acked.
  - `test_missing_group_is_recreated`: `ensure_group`, `DEL` the temporary stream, `poll_once` returns 0 without
    raising, and `XINFO GROUPS` then shows the group.
  - `test_started_consumer_delivers_and_stops`: `start()`, send, handler called within 5 s, `stop()` within
    5 s.
  - `test_stream_is_trimmed`: transport with `maxlen=100`, 1 000 sends, `XLEN` is at most 300 (approximate
    trimming).
  - `test_testing_redis.py::test_temporary_stream_deletes_only_its_key`: inside the block create the stream
    and an unrelated `afi_test:other:<uuid>` key; after the block (also when the body raises) the stream is
    gone and the other key still exists (then delete that other key, which the test created).
- **Done when:** `pytest kernel -rs` is green with Redis reachable, the Redis tests skip cleanly (reported
  by `-rs`) with `REDIS_URL=redis://127.0.0.1:1/0`, and `lint-imports` passes.

### U4: Entry-point bus wiring, test isolation, and the cross-process proof

- **Module:** `platform/app`
- **Depends on:** U1, U2, U3
- **Files:** `platform/app/bus.py` (new), `platform/conftest.py`, `platform/app/tests/test_bus.py` (new)
- **Change:** implement `app/bus.py` as in Interfaces. In `platform/conftest.py`, next to the existing
  `setdefault` lines, add `os.environ["EVENTS_TRANSPORT"] = "memory"` (plain assignment) with a one-line
  comment: the suite never attaches the global bus to a shared stream; Redis tests build their own transport
  and pass `EVENTS_TRANSPORT=redis` to child processes explicitly.
- **Tests** (`app/tests/test_bus.py`). Child processes: `subprocess` with `[sys.executable, "-c", SCRIPT]`,
  `cwd=PLATFORM_DIR` (`Path(__file__).resolve().parents[2]`), `env=os.environ | {"REDIS_URL": url,
  "EVENTS_TRANSPORT": "redis", "EVENTS_STREAM": stream}`, a hard timeout of 60 s; any test that attaches the
  global bus restores it (`bus.use_transport(None)`) in `finally`.
  - `test_memory_mode_leaves_bus_local`: `connect("api", consume=True, settings=Settings(events_transport=
    "memory"))` returns None and `bus.transport` stays None.
  - `test_unreachable_redis_does_not_break_the_process` (no Redis needed): settings on
    `redis://127.0.0.1:1/0`; `connect("api", consume=True, ...)` returns a connection, a publish on the global
    bus does not raise, `close()` returns within 5 s, then `bus.transport` is None and the consumer is not
    running; a second `close()` is a no-op.
  - `test_connected_closes_on_error`: the context manager detaches the transport when the body raises.
  - `@pytest.mark.redis test_event_published_in_another_process_reaches_this_one`: the parent creates group
    `api` on a temporary stream with a consumer on a fresh `EventBus`; the child runs `from app.bus import
    connect; connect("cli", consume=False)` then `bus.publish(Event("platform.test_ping", {"n": 1, "text":
    "<Arabic sample>"}, "platform"))` and prints the event id; the parent polls `poll_once` until it has
    the event or 15 s pass, and asserts the id printed by the child, name, source and payload.
  - `@pytest.mark.redis test_subscriber_in_another_process_receives_event_published_here`: the parent creates
    group `worker` on a temporary stream first (so no race), starts the child with `Popen`; the child runs
    `connect("worker", consume=True)`, subscribes a handler on the global bus that prints the received event's
    id as one line and exits 0 on the first event (exits 1 after 20 s); the parent publishes through a
    `RedisStreamTransport` on that stream, waits for the child (30 s) and asserts its output is the id.
- **Done when:** `pytest app/tests/test_bus.py -rs` is green with Redis, the two Redis tests skip cleanly
  without it, and the whole suite `pytest -rs` still passes (proves the conftest isolation).

### U5: Worker wiring and the regression test for the dropped daily alerts

- **Module:** `platform/app`
- **Depends on:** U4
- **Files:** `platform/app/worker.py`, `platform/app/tests/test_worker_events.py` (new)
- **Change:** in `app/worker.py`, keep the Celery app, the beat schedule and both task bodies unchanged
  (the `bus.publish` call at `:31` stays exactly as it is). Add three receivers connected with
  `celery.signals`: `attach_event_transport(**_)` on `worker_init` (calls `app.bus.attach_transport()`),
  `start_event_consumer(**_)` on `worker_ready` (subscribes `log_received_event` to `"*"` on the global bus,
  then `app.bus.start_consumer("worker")`, keeping the consumer in a module global), and
  `stop_event_consumer(**_)` on `worker_shutdown` (stops it, unsubscribes the logger, detaches the
  transport). `log_received_event(event)` logs at INFO `"event received: %s %s from %s"` with name, id and
  source only, never the payload. Update the module docstring.
- **Tests** (`app/tests/test_worker_events.py`):
  - `@pytest.mark.redis test_worker_alerts_reach_another_process` (the regression test for #67; it fails on
    the old code because the worker's events never leave its process): the parent creates group `api` on a
    temporary stream with a consumer on a fresh `EventBus` subscribed to `proc_contracts.alert_raised`; the
    child script imports `app.worker`, calls `app.worker.attach_event_transport()`, replaces
    `modules.proc_contracts.contract.list_alerts` with a function returning two synthetic stand-ins (a tiny
    class with `level` and `model_dump(mode=None)` returning `{"lot_id": "synthetic-1", "level":
    "escalation"}` and `{"lot_id": "synthetic-2", "level": "due"}`), runs `app.worker.daily_alerts.run()`
    and prints the summary as JSON. Assert the child's summary is `{"alerts": 2, "by_level": {"escalation":
    1, "due": 1}}` and the parent receives exactly those two payloads, source `proc_contracts`, within 15 s.
  - `test_no_alert_publishes_nothing` (memory mode, in-process, no Redis): `list_alerts` monkeypatched to
    `[]`, a subscriber on the global bus (unsubscribed in `finally`), `daily_alerts.run()` returns
    `{"alerts": 0, "by_level": {}}` and the subscriber saw nothing.
  - `test_received_event_log_has_no_payload` (caplog): the log line contains name, id and source and does not
    contain a payload value such as `"synthetic-1"`.
  - `test_worker_signal_receivers_in_memory_mode`: with the test session's memory mode, calling
    `attach_event_transport()`, `start_event_consumer()` then `stop_event_consumer()` leaves `bus.transport`
    None, starts no thread, and leaves no `"*"` subscriber behind.
- **Done when:** `pytest app/tests/test_worker_events.py app/tests/test_entry_points.py -rs` is green with
  Redis, and the Redis test skips cleanly without it.

### U6: API, voice and CLI wiring

- **Module:** `platform/app`
- **Depends on:** U4
- **Files:** `platform/app/api.py`, `platform/app/voice.py`, `platform/app/cli.py`,
  `platform/app/tests/test_entry_point_events.py` (new)
- **Change:** `api.py`: pass a `lifespan` to the existing `FastAPI(...)` call at `:20` that does `with
  connected("api", consume=True): yield`; nothing else in the file changes. `voice.py`: the same with role
  `voice`. `cli.py`: wrap only the last line of `main` (`return args.func(args)`, after `parser.parse_args`) in
  `with connected("cli", consume=False):` so the parsing, exit codes and output of every command are
  unchanged (`_record_step` at `:45-54` returns 2 on `EventRejected`).
- **Tests** (`app/tests/test_entry_point_events.py`):
  - `test_api_lifespan_memory_mode`: `with TestClient(app):` `/health` answers and `bus.transport` is None
    inside and after.
  - `@pytest.mark.redis test_api_lifespan_consumes_and_cleans_up` and the same for `voice`: a fixture sets
    `REDIS_URL`, `EVENTS_TRANSPORT=redis` and a temporary `EVENTS_STREAM` with `monkeypatch.setenv` and calls
    `get_settings.cache_clear()` before and after; inside `with TestClient(app):` a handler subscribed on
    the global bus for `platform.test_ping` (unsubscribed in `finally`) receives an event sent by a separate
    `RedisStreamTransport` within 10 s; after the block `bus.transport` is None and the group (`api`,
    respectively `voice`) exists on the stream.
  - `@pytest.mark.redis test_cli_publishes_to_redis`: same fixture; `modules.proc_contracts.contract.
    record_event` monkeypatched to publish a synthetic `proc_contracts.step_recorded` event on the global bus
    and then raise `EventRejected`; run `cli.main(["record-step", "synthetic-1", "evaluation_report", "2026-11-27", "--by",
    "tester", "--confirm"])` (shape of `app/tests/test_entry_points.py:37`); it returns 2 as today; a consumer on the
    temporary stream (group created before the call) receives the synthetic event; after `main`,
    `bus.transport` is None.
- **Done when:** `pytest app -rs` is green with Redis, the Redis tests skip cleanly without it.

### U7: Compose, environment example and README

- **Module:** repository root (ops and docs)
- **Depends on:** U2 (setting names)
- **Files:** `docker-compose.yml`, `.env.example`, `README.md`
- **Change:**
  - `docker-compose.yml`: in the `x-platform` environment add `EVENTS_TRANSPORT: redis` and
    `EVENTS_STREAM: ${EVENTS_STREAM:-afi:events}`; give `redis` a healthcheck (`redis-cli ping`, interval 5 s,
    retries 10); switch `api` and `worker` `depends_on.redis` to `service_healthy`. Leave every other
    service, port and default as the base branch has it. No `voice` service.
  - `.env.example`: under `# Redis / Celery`, add `EVENTS_TRANSPORT=redis` and `EVENTS_STREAM=afi:events`
    with a French comment (memory = events stay in one process, tests only).
  - `README.md` (French): a short "Bus d'événements" section: callers publish and subscribe on
    `kernel.events.bus`; with `EVENTS_TRANSPORT=redis` events travel on the Redis stream `EVENTS_STREAM`; one
    consumer group per role (`api`, `worker`, `voice`): every role receives every event, each event is handled
    once per role; handlers must tolerate the loss of an event on a crash (at most once) and may deduplicate
    on `Event.id`; the test suite runs in memory mode and the Redis tests (`-m redis`) need `docker compose
    up -d redis`, and skip otherwise. Add `EVENTS_TRANSPORT` and `EVENTS_STREAM` rows to the variables
    table next to `REDIS_URL` (`:184`), and mention under the worker command (`:78`) that the worker logs
    each event it receives.
- **Tests:** none of its own (no code). Verified by `docker compose config -q` succeeding and by the
  image test run by the dispatching session.
- **Done when:** `docker compose config -q` exits 0 (run by the dispatching session if Docker is not
  available to the unit).

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency; disjoint files (`events.py` + new test vs `config.py` + its test) |
| 2 | U3, U7 | U3 needs U1's codec and bus; U7 needs U2's setting names; disjoint files |
| 3 | U4 | Needs U1, U2 and U3 |
| 4 | U5, U6 | Both need U4's `app/bus.py`; disjoint files (`worker.py` vs `api.py`, `voice.py`, `cli.py`) |

## Test strategy

Three points of truth: the Approach and Interfaces sections (spec), the tests named per unit, and the code.

- **Runs everywhere, including GitHub CI (no Redis):** the envelope codec and its boundaries (U1), the
  memory-mode semantics kept byte for byte (the unchanged `test_events_telemetry.py`), the transport hook
  with a fake transport, the settings boundaries (U2), and every "Redis unreachable" behaviour (U3, U4): an
  unreachable URL on port 1 fails fast, so these tests need no service.
- **Runs where Redis is reachable** (the image-test stage, or locally with the throwaway Redis the
  dispatching session provides): every `@pytest.mark.redis` test, including the two cross-process proofs of
  #4 (U4) and the regression test of #67 (U5). They skip, reported by `-rs`, when Redis is absent, which is
  the GitHub CI case: the gap is covered by the image test, which must report them as passed, not skipped.
- **Regression proof for #67:** `test_worker_alerts_reach_another_process` drives the real task body and the
  real worker wiring in a child process; on the base branch the alerts stay in the child's in-process bus and
  the parent receives nothing (the test fails; it also cannot import the new names).
- **Isolation:** every Redis test uses its own `afi_test:events:<uuid>` key and deletes only that key; no
  `FLUSHDB`, `FLUSHALL` or pattern deletes; consumers in tests run on fresh `EventBus()` instances except
  where the entry-point wiring itself is under test, and those restore the global bus in `finally`.
- No test needs AFI's data. The existing `afi_data` test of the daily alerts keeps working in memory mode.

Commands, from `platform/`: `lint-imports`; `pytest -rs`; `pytest -m redis -rs` with `REDIS_URL` pointing at
a reachable Redis (must show zero skips there).

## Edge cases

- Payload not JSON-serialisable (a `datetime`, a `set`), NaN or infinity: `publish` raises before any
  delivery, in both modes, so the defect shows in tests.
- `Event.at` naive: rejected at encode; an envelope with a naive `at` is rejected at decode.
- Tuples in a payload come back as lists and non-string keys as strings on the Redis side: callers already
  pass `model_dump(mode="json")`, which produces neither; documented in the docstring.
- An undecodable or future-version entry (`v` = 2) in the stream: logged, acked, skipped; the next entry is
  delivered.
- A handler that raises: logged, other handlers still run, the entry is acked (same rule as in memory).
- Redis down at publish: logged at ERROR with name and id, the caller continues; down at consumer start or
  during the loop: warnings, backoff up to 30 s, clean stop.
- Stream or group deleted while running: the consumer recreates the group on `NOGROUP`.
- A group created after events were published does not replay them (`$`); a restarted process keeps its
  group's position, so events published while it was down are delivered when it is back.
- Two replicas of one role: each event handled by exactly one of them.
- Approximate trimming at 10 000 entries: a role that lags by more than that loses the oldest events
  (logged nowhere; acceptable at this volume, see Risks).
- Zero alerts: the daily task publishes nothing and returns `{"alerts": 0, "by_level": {}}`.
- Celery prefork: the transport attached in `worker_init` is inherited by the children; redis-py detects
  the new pid and opens fresh connections.

## Project rules

- **Numbers from code.** Not touched: the bus moves facts computed elsewhere; no deadline, penalty or score
  is produced or changed here.
- **Humans decide (BF18).** Unchanged: no handler sends anything outside; the worker's only handler logs the
  event name, id and source. Notifying people stays a human decision, as the task docstring already says.
- **Data protection.** No model call is added. Payloads go to the platform's own Redis, the same trust zone
  as its PostgreSQL; logs carry no payload. Test fixtures are synthetic.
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
  because the suite is forced to memory mode (U4).
- **`Event` model:** gains a trailing `id` field with a default; positional constructions
  (`kernel/tests/test_events_telemetry.py`, both publishers) are unaffected. `publish` now raises on a
  non-JSON payload; both production payloads are `model_dump(mode="json")`.
- **Settings:** two new fields; `kernel/tests/test_config.py:48` updated in U2. Nothing else enumerates the
  settings fields.
- **Entry points:** `app/api.py` gains a lifespan (existing tests build `TestClient(app)` without `with`, see
  `app/tests/test_api.py:9`, so no lifespan runs there); `app/voice.py` the same
  (`app/tests/test_entry_points.py` voice health test unaffected); `app/cli.py` keeps its exit codes and
  output; `app/worker.py` gains signal receivers only.
- **Compose:** `api` and `worker` now wait for a healthy Redis; nothing else changes. No `voice` service
  exists to wire.
- **Routes, tables, screens, roles:** none changed. No migration.
- **Other open pull requests:** #80 (proc_rules, proc_importers, proc_contracts contract and service) and #81
  (`kernel/data_levels.py`, contracts of inference, guards, identity, audit) share no file with this plan.
  #82 is the base.

## Risks and open questions

- Non-blocking: **default `EVENTS_TRANSPORT=redis`.** Chosen so a deployment cannot silently fall back to
  the #67 behaviour. Proceeding on it; the cost is that an entry point started without Redis logs
  connection warnings (the worker cannot run without Redis anyway, it is the Celery broker).
- Non-blocking: **at-most-once on crash, no pending recovery.** Entries read but not acked by a consumer that
  died stay pending under its name (names include the pid). Both current events are recomputable from
  stored state. Follow-up if a handler ever needs at-least-once: `XAUTOCLAIM` of stale pending entries.
- Non-blocking: **trimming at ~10 000 entries** may drop events for a role that lags far behind. Fine for the
  MVP volume (one alert batch a day plus recorded steps).
- Non-blocking: **no outbox.** An event whose send fails after the database commit is lost (logged). Same
  reasoning as above; an outbox table is a later decision.
- Open blocker issues: none listed on #4. #82 is unmerged; this branch is stacked on it and its pull
  request targets it.
- No `BLOCKING` question.

## Verification

1. Quality gates from `platform/`: `lint-imports`; `pytest -rs` (Redis tests skipped without Redis);
   `REDIS_URL=<throwaway> pytest -m redis -rs` with zero skips.
2. Real path: `docker compose up -d --build`; then
   `docker compose exec worker celery -A app.worker call proc_contracts.daily_alerts`; `docker compose logs
   worker` shows one `event received: proc_contracts.alert_raised ...` line per alert (consumed by the
   worker's own group, which proves the round trip through Redis), and
   `docker compose exec redis redis-cli XINFO GROUPS afi:events` shows the groups `api` and `worker` with
   `pending` 0 and `entries-read` advancing. Without AFI's data mounted the task publishes zero alerts; the
   cross-process tests are then the proof.
3. Regression signal after merge: the `worker` group missing from `XINFO GROUPS`, `pending` growing, or
   `event not sent` errors in the API or worker logs.

## Out of scope

- Real handlers (notifications, stored alerts, insights capture): later issues subscribe through this bus.
- A `voice` Compose service and images (S1-12).
- At-least-once delivery, pending-entry recovery, an outbox, dead-letter handling.
- Redis in GitHub CI (the image test covers the Redis tests).
- Server-sent events or WebSocket push of events to screens.

## Design review

Filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort `max`), before anything
is built.
