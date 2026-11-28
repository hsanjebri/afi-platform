# Insights engine: event capture, schema, nightly summaries, privacy rule

- **Issue:** #14 (kata `x4sz`)
- **Status:** Audited (round 1: audit and red team SOUND WITH FIXES; rulings applied)
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/insights`, `platform/modules/identity`, `platform/modules/proc_contracts`,
  `platform/modules/proc_importers`, `platform/kernel` (consumer-group start id, one test-inventory entry),
  `platform/app` (bus, worker), `.env.example`
- **Plan item:** D1-13, R1-11 (engine part only) · phase 1 · wave 1
- **Base:** `origin/main` at `5b2872d` (rebased from `800baf9` after #10 merged; of this plan's files only
  `kernel/tests/test_migrations_all.py` changed, gaining the `retrieval` entry)
- **Date:** 2026-11-27, revised 2026-11-28

## Context

The insights dashboards (Rassed R1-11 and R1-17, Dalila D1-14) need a record of what people and jobs did,
built from day one so the phase-2 views have history. Issue #14 asks for the engine, not the views: modules
publish structured events, insights stores them in its own schema, a worker job rebuilds a nightly summary
table, and a breakdown is shown only when at least 5 distinct sessions are in it. No message text is stored.

The decision-maker ruled on scope before planning (issue comment 7226474210): capture goes through the event
bus; insights stores an allowlisted projection only; the session is represented by a keyed hash (HMAC) whose
key comes from `.env` and fails closed; worker and import events have no session and never count toward the
threshold; the threshold is 5, tested at 4 and 5; one Celery beat job rebuilds a day window in one
transaction, idempotently; capture is deduplicated on the bus event id. The four dashboard view stubs in the
insights contract stay unchanged (they belong to #74 and #36).

After audit round 1 the decision-maker ruled again ("Ruling after audit round 1" on the issue): the import
publishes before its audit write; the HMAC moves to the publisher side (identity's `session_ref`, key
`SESSION_REF_KEY`), so the raw session id never enters the bus; the threshold counts the largest number of
sessions under one key fingerprint; the nightly window comes from wall-clock time; the worker's consumer
group starts at the beginning of the stream; capture writes through an injectable store so no existing test
writes a database. This revision applies those rulings.

The repository is public: tests use synthetic lots and markers, never AFI rows.

## Current state

Event bus:

- `platform/kernel/events.py:35-41`: `Event(name, payload, source, at, id)`; `id` is `uuid4().hex`, `at` is
  timezone-aware UTC. No actor, session or target field. The envelope is `{v, id, name, source, at, payload}`
  (`:53-69`).
- `platform/kernel/events.py:142-159`: `deliver` runs exact-name handlers, then `"*"`; a raising handler is
  logged by name, id and class and counted as failed, never propagated.
- `platform/kernel/events.py:164-175`: memory mode runs handlers synchronously in the publisher; with a
  transport, `publish` sends and runs no handler, and a send error is logged, not raised ("Raises only for a
  payload that is not JSON").
- `platform/kernel/events_redis.py:169-174`: `RedisStreamConsumer.ensure_group` creates the group with
  `xgroup_create(..., id="$", mkstream=True)` and swallows `BUSYGROUP`. It is called from `start()`
  (`:298-304`), from the poll path when the group is missing (`:268`) and on reconnect (`:317`). No start-id
  parameter exists (`__init__` at `:132-136`). Streams are trimmed (`DEFAULT_MAXLEN = 10_000`, `:24`; `xadd`
  with `maxlen`, `:128`).
- `platform/kernel/events_redis.py:205-225`: an entry is acknowledged only when every handler of the role
  succeeded; otherwise it is reclaimed after 60 s and dead-lettered to `<stream>:dead` after 5 failures.
- `platform/app/bus.py:50-57`: `start_consumer(group, settings=None)` builds the `RedisStreamConsumer` with the
  role as group name and starts it; it returns `None` in memory mode. `:7-9`: subscribe before starting.
- `platform/app/worker.py:21` Celery timezone `Africa/Tunis`; `:22-24` beat schedule holds only
  `rassed-daily-alerts`; `:29-31` `log_received_event`; `:39-47` `start_event_consumer` subscribes the logger on
  `"*"`, calls `event_bus.start_consumer("worker")` (`:45`) and unsubscribes in memory mode; `:50-57`
  `stop_event_consumer`; `:66-71` task `proc_contracts.daily_alerts` lazily imports the proc_contracts contract.
- `platform/app/cli.py:175-176` attaches the transport publish-only, so CLI publishes reach the worker.

Publishers (the only two `bus.publish` calls outside tests):

- `platform/modules/proc_contracts/service.py:211-223`, `record_event`: publishes `proc_contracts.step_recorded`
  at `:221` with `RecordedEvent.model_dump(mode="json")` (`contract.py:166-178`): `id`, `lot_id`, `step`, `on`,
  `previous`, `recorded_by` (a user id), `recorded_at`, `correction`, `note` (free text), `status_before`,
  `status_after`, `flags`.
- `platform/modules/proc_contracts/service.py:352-421`, `sync_alerts`: the resolution loop (`~:397-402`) never
  publishes; the publish loop (`~:407-412`) publishes `proc_contracts.alert_raised` with
  `StoredAlert.model_dump(mode="json") | {"change": ...}` (`contract.py:248-269`), `change` in `raised`,
  `level_changed`, `seen_again`. **Correction to the scope ruling's wording:** `alert_level_changed` and
  `alert_seen_again` are not separate bus events; they are `alert_raised` with that `change` value. The payload
  carries free text: `message`, `source`, `legal_reference`, `audience`, `flags`.
- `platform/modules/proc_contracts/service.py:435-455`: `acknowledge_alert(alert_id, by, note, repo, now)`
  publishes nothing. Contract wrappers: `record_event :181-185`, `acknowledge_alert :326-330` (no `repo`/`as_of`).
  HTTP: `adapters/http.py:47-55` `post_event`, `:85-97` `post_acknowledge`, both with
  `user = Depends(identity.current_user)`. CLI `app/cli.py:79` passes a free `--by` string.
- `platform/modules/proc_importers/service.py:30-53`, `run_import`: `contracts.replace_all` commits at `:36`;
  `:37-40` build the report and read back the committed rows for `run_id`; `:41-52` the audit `_write`
  (wraps `audit.record`, raises `AuditWriteFailed` / `AuditRejected`, `:70-81`); `:53` returns. Nothing is
  published. Only caller is the CLI.

Identity:

- `platform/modules/identity/adapters/http.py:67-80`: `session_user(request)` reads the `afi_session` cookie
  (`contract.py:21`), calls `contract.authenticate(token)`, caches on `request.state.identity_user`. Login is
  `POST /auth/login` (`:90`).
- `platform/modules/identity/contract.py:178-181`: `current_user(request)`. `User` carries no session field.
- `platform/modules/identity/passwords.py:47-48`: `hash_token(token)` is unkeyed SHA-256. The sessions table key
  is `token_hash` (`adapters/sql.py:49-56`), the direct lookup key to `user_id`. No `hmac` use in identity.
- `platform/modules/identity/settings.py:11-26`: `IdentitySettings` (prefix `IDENTITY_`, seven fields,
  `REPO_ROOT/.env`), `lru_cache` getter. `tests/test_settings_documented.py:19-31` iterates that class's fields,
  asserts exactly 7, and checks `.env.example` and `README.md`.
- `platform/modules/identity/testing.py:15-43`: `use_memory_identity`, `add_account`, `sign_in`,
  `signed_in_client`.

Insights:

- `platform/modules/insights/contract.py:11-12` `SCHEMA`, `PLANNED`; models `:15-45`; view stubs `:48-69`;
  `health :72-73` returns `stub_health`. `service.py:4-20`: every function raises `NotImplementedError`.
- `platform/modules/insights/migrations/insights_0001_schema.py` creates the schema only.
- `platform/modules/insights/tests/test_contract.py` asserts `health().status == "stub"` and that
  `expiry_watchlist()` raises `NotImplementedError`. Both must keep passing.

Prior art to copy:

- `platform/modules/audit/adapters/sql.py:65-81`: SQLAlchemy Core under `MetaData(schema=SCHEMA)`,
  `pg_insert(...).on_conflict_do_nothing(...).returning(...)`, `_migrated()` wrapper.
- `platform/modules/audit/migrations/audit_0002_events.py`: migration as a frozen copy of the tables.
- `platform/modules/audit/contract.py:26`: `ActorKind = Literal["user", "agent", "api_client", "system"]`.
- `platform/modules/audit/tests/test_store_sql.py:26-33`: per-file `engine` fixture with
  `temporary_database()`, `migrations.upgrade(engine=eng)`, `integration` marker.
- `platform/kernel/tests/test_events_redis.py:203-215` (`test_group_sees_only_events_after_creation`) and its
  `_consumer` / `_group` / `temporary_stream` helpers: the pattern for a start-id test.
- `platform/modules/proc_importers/tests/test_import_audit.py:22-42` `committed` fixture; `:74-91` makes the
  audit write fail by patching `audit.record`.
- `platform/app/tests/test_api_stored_alerts.py:11-29` and `test_session_actor.py`: HTTP tests with
  `signed_in_client` and an in-memory proc_contracts repository.

Tests and gates:

- `platform/kernel/tests/test_migrations_all.py:33-44`: `EXPECTED_RELATIONS`; the `insights` schema is covered
  today only by the `owners()` spread, so its new tables need an explicit entry.
- `platform/app/tests/test_schema_isolation.py`; `platform/app/tests/test_architecture.py:10` runs
  `lint-imports`; `pyproject.toml:62-83`: modules may import other modules' `contract` only; `app` may import
  any module file (`app/tests` already imports `modules.identity.testing`).
- `platform/app/tests/test_worker_events.py:28-37`: `_restore_bus` and the autouse `_bus_restored` fixture;
  `:130-171` `test_worker_consumer_logs_a_real_event` starts the worker consumer on real Redis and sends
  `proc_contracts.alert_raised` with a marker payload. Its other tests do not run the worker consumer (the
  child process at `:40-56` only runs `daily_alerts`).
- `platform/conftest.py:20-26` pins `AS_OF=2026-11-27`, `EVENTS_TRANSPORT=memory`, `AUDIT_STORE=memory`.
- `platform/kernel/config.py:162,200-201`: `today()` returns `AS_OF` when set; no wall-clock helper.
  `.env.example:35` pins `AS_OF`. No `zoneinfo` use and no `tzdata` dependency (`pyproject.toml:10-30`).
- CI (`.github/workflows/tests.yml`, job `platform`) starts Postgres and Redis, sets `AFI_TESTS_FORBID_SKIPS=1`;
  any skip without the `afi_data` marker fails the run.

**What does not exist:**

- No module subscribes to the bus; the only subscriber is the worker's logger.
- No session or actor kind in any event; no request-scoped context; services receive plain `by` strings.
- No identity function returning a session reference; no `SESSION_REF_KEY` setting.
- No bus event for alert acknowledgement, alert resolution or the AFI import.
- No insights table, store, Celery task or beat entry.
- No consumer-group start id other than `$`.
- No environment notion (`APP_ENV`, "production") in the platform.

## Approach

**Capture.** Each owning module publishes its own action. Payloads keep every key they carry today and add
three: `session_ref`, `session_key_fp` and `actor_kind` (audit's `ActorKind`). The raw identity session id
(`token_hash`) and the cookie token **never enter the bus**: identity computes the reference, and the HTTP
adapters pass it explicitly through the service call. Insights subscribes in the **worker only**, one handler
per exact event name, registered before the worker consumer starts, and writes through an injectable store.

Events captured (`insights.contract.CAPTURED_EVENTS`):

| Event | Publisher | Target id | Session |
| --- | --- | --- | --- |
| `proc_contracts.step_recorded` (exists, gains 3 keys) | `record_event` (HTTP, CLI) | `lot_id` | HTTP: reference; CLI: null |
| `proc_contracts.alert_raised` (exists, gains 3 keys) | `sync_alerts` | `str(id)` | null, `system` |
| `proc_contracts.alert_acknowledged` (new) | `acknowledge_alert` (HTTP, CLI) | `str(alert_id)` | HTTP: reference; CLI: null |
| `proc_contracts.alert_resolved` (new) | `sync_alerts` | `str(alert_id)` | null, `system` |
| `proc_importers.import_completed` (new) | `run_import` (CLI) | `run_id` | null, `system` |

New payloads, exactly (JSON mode):

- `proc_contracts.alert_acknowledged`: `{"alert_id": int, "lot_id": str, "milestone": str, "level": AlertLevel, "session_ref": str | None, "session_key_fp": str | None, "actor_kind": ActorKind}`. No `by`, no `note`.
- `proc_contracts.alert_resolved`: `{"alert_id": int, "lot_id": str, "milestone": str, "level": AlertLevel, "session_ref": None, "session_key_fp": None, "actor_kind": "system"}`.
- `proc_importers.import_completed`: `{"run_id": str, "as_of": "YYYY-MM-DD", "regenerated_from_raw": bool, "tender_lots": int, "plan_items": int, "reapplied_steps": int, "conflicts": int, "orphan_events": int, "session_ref": None, "session_key_fp": None, "actor_kind": "system"}`.
- `step_recorded` and `alert_raised` keep every existing key and add the three (`alert_raised`: always
  `None`, `None`, `"system"`).

**Session reference (publisher side).** Identity owns it:

- `identity.contract.SessionRef` (frozen model): `ref: str` (64 lowercase hex), `key_fp: str` (8 lowercase hex).
- `identity.contract.session_ref(request) -> SessionRef | None`: `None` when nobody is signed in (no, invalid
  or expired cookie); otherwise `ref = HMAC-SHA256(key, token_hash.encode()).hexdigest()` where
  `token_hash = passwords.hash_token(cookie)`, and `key_fp = sha256(key).hexdigest()[:8]`.
- The key is `SESSION_REF_KEY` in `.env` (no prefix, as the ruling names it), read by a separate settings class
  `SessionRefSettings` in `modules/identity/settings.py`, so `IdentitySettings` and its seven-field
  documentation test stay unchanged. `key` is the UTF-8 of the stripped secret; fewer than 32 characters
  counts as missing.
- **Fail closed:** with a signed-in request and a missing or short key, `session_ref` raises
  `SessionRefKeyMissing`; it never returns an unkeyed, weak or raw value.
- **What a publisher does with that refusal.** The proc_contracts HTTP adapters catch `SessionRefKeyMissing`
  only, log one error naming `SESSION_REF_KEY` (never a value), and carry out the action with
  `session = None`. The action is a procurement record and is not refused because an analytics key is absent;
  the event then has no session, so it never counts toward any threshold and nothing extra is released (see
  Design review and the open questions).

**Projection (the privacy rule).** `modules/insights/projection.py` is pure. `project(event)` returns a
`CapturedEvent` or `None` (rejected). It keeps: `event_id = event.id`, `name`, `module = event.source`, `at`,
`target_id`, `session_ref`, `session_key_fp`, `actor_kind`, and `attrs`, a dict built **only** from a
per-event allowlist of `field -> kind`. Kinds and their checks:

- `code`: a string in a closed set (from `proc_contracts.contract` literals via `typing.get_args`, or a set
  written in the allowlist), or, for open codes (`milestone`, `rule_id`), matching `^[a-z0-9_]{1,64}$`;
- `id`: a string matching `^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$` (no spaces, so no sentence fits);
- `int`: an `int` that is not a `bool`, `|v| <= 10**9`;
- `bool`; `date`: a string that `date.fromisoformat` accepts and that is exactly 10 characters;
- `count`: the `len()` of a list (used for `flags`), never its content.

A value that fails its kind is dropped; a key not on the allowlist is dropped. The allowlist:

| Event | `target_id` from | `attrs` |
| --- | --- | --- |
| `step_recorded` | `lot_id` (id) | `step` (code, `Step`), `on` (date), `previous` (date), `correction` (bool), `status_before`, `status_after` (code, `TenderStatus`), `n_flags` (count of `flags`) |
| `alert_raised` | `id` (int, as str) | `lot_id` (id), `n` (int), `milestone` (code), `level` (code, `AlertLevel`), `change` (code, {raised, level_changed, seen_again}), `due` (date), `days_left` (int), `kind` (code, {legal, contractual, internal, recommendation}), `rule_status` (code, {active, to_confirm, inactive}), `rule_id` (code), `status` (code, `AlertStatus`) |
| `alert_acknowledged`, `alert_resolved` | `alert_id` (int, as str) | `lot_id` (id), `milestone` (code), `level` (code, `AlertLevel`) |
| `import_completed` | `run_id` (id) | `as_of` (date), `regenerated_from_raw` (bool), `tender_lots`, `plan_items`, `reapplied_steps`, `conflicts`, `orphan_events` (int) |

`target_id` is `None` when its source fails its kind. The event is rejected (`None`, logged by name and id
only) when `event.name` is not in `CAPTURED_EVENTS` or `event.source` differs from the name's prefix.

Session fields: `session_ref` is kept as received only when it matches `^[0-9a-f]{64}$` **and**
`session_key_fp` matches `^[0-9a-f]{8}$`; otherwise both are `None` (a reference without a key fingerprint
cannot be attributed to a key and never counts). `actor_kind` is the payload value when it is in `ActorKind`,
else `"user"` when a session was kept, else `"system"`. Insights holds no key and computes no hash.

**Storage.** Migration `insights_0002_events` creates:

- `insights.events`: `event_id text PRIMARY KEY` (1 to 64 chars), `name text NOT NULL`, `module text NOT NULL`,
  `at timestamptz NOT NULL`, `target_id text NULL`, `session_ref char(64) NULL`, `session_key_fp char(8) NULL`,
  `CHECK ((session_ref IS NULL) = (session_key_fp IS NULL))`, `actor_kind text NOT NULL`,
  `attrs jsonb NOT NULL DEFAULT '{}'`, `captured_at timestamptz NOT NULL DEFAULT now()`; index on `(name, at)`.
- `insights.daily_summary`: `day date`, `event_name text`, `dimension text`, `value text`, `n_events int`,
  `n_sessions int`; primary key `(day, event_name, dimension, value)`. No timestamp column, so two rebuilds of
  the same data produce identical rows.

**Capture through an injectable store.** `insights.contract.CaptureStore` is a `Protocol` with one method,
`insert_event(captured: CapturedEvent) -> bool` (`True` stored, `False` duplicate). `service.capture(event,
store=None)` uses, in order: the `store` argument, the store installed with the contract's context manager
`capture_store(store)`, else the SQL store on `kernel.db.get_engine()`. The installed store is a plain module
global in `service`, not a `ContextVar`, because the Redis consumer runs handlers in its own thread. The SQL
store does `INSERT ... ON CONFLICT (event_id) DO NOTHING RETURNING event_id`; a database error raises
`InsightsUnavailable` (so the event is redelivered).

**Summaries.** A day is the Africa/Tunis calendar day, computed in SQL (`(at AT TIME ZONE 'Africa/Tunis')::date`),
so no Python time-zone data is needed (`tzdata` is not a dependency). A group is
`(day, event_name, dimension, value)`; for every event name there is a total group `("all", "")`, plus one group
per value of each dimension in `projection.DIMENSIONS`:
`step_recorded: (step, status_after)`, `alert_raised: (change, milestone, level)`,
`alert_acknowledged: (milestone, level)`, `alert_resolved: (milestone,)`, `import_completed: ()`.

- `n_events = count(*)` of the group.
- `n_sessions` = **the largest number of distinct `session_ref` held by one `session_key_fp` in the group**:
  count distinct references per fingerprint, then take the maximum (0 when the group has no session). Never
  the sum across fingerprints, so a key change cannot make one session count twice.

`rebuild_summaries(day_from, day_to)` runs, in **one** `engine.begin()` transaction:
`pg_advisory_xact_lock(hashtext('insights_daily_summary'))`, `DELETE` the window, `INSERT ... SELECT` the
groups of events whose Tunis day is in the window. Days outside the window are untouched. The window must have
`day_from <= day_to` and span at most 366 days (`ValueError` otherwise).

`rebuild_recent_summaries(days=7, now=None)` rebuilds `[t - days, t - 1]` where `t` is the Africa/Tunis date of
the **wall clock** (`now` defaults to `datetime.now(UTC)`; `t` is computed in SQL as
`(CAST(:now AS timestamptz) AT TIME ZONE 'Africa/Tunis')::date`). It never reads `get_settings().today()` or
`AS_OF`, which `.env.example:35` pins and which would freeze the window. Celery task
`insights.nightly_summaries` runs it at 02:30 Africa/Tunis from the beat schedule.

**Threshold.** `breakdowns(day_from, day_to, event_name=None)` reads summary rows and returns only those with
`n_sessions >= MIN_SESSIONS` (5), through the pure function `projection.visible(rows)`. Each group is judged on
its own row, so a total can be released while one of its subgroups is suppressed. Smaller groups are omitted,
not rounded, and no count of omitted groups is returned. Groups are per day; no function adds `n_sessions`
across days.

**Worker consumer group from the stream start.** `RedisStreamConsumer` gains a keyword-only
`start_id: Literal["$", "0"] = "$"` used by `ensure_group` (the default keeps every other role as today);
`app.bus.start_consumer` gains the same keyword and passes it through; the worker calls
`start_consumer("worker", start_id="0")`. On the first creation of the `worker` group (a fresh deployment, or a
group recreated after loss), the retained stream (at most `EVENTS_MAXLEN` entries) is delivered to the worker's
handlers; event-id deduplication makes that replay safe for insights, and the logger logs names and ids only.
Where the `worker` group already exists, `BUSYGROUP` leaves it untouched: capture starts at deployment.

**Import capture.** `run_import` publishes `import_completed` right after `replace_all` commits and the
committed rows are read back for `run_id` (`:37-40`, reads only), **before** the audit `_write` at `:41`. A
failed audit write cannot hide a committed import. `bus.publish` does not raise on a transport failure
(`kernel/events.py:170-174`), so publishing first cannot prevent the audit write either.

Rules later work relies on, each with its test:

1. No free text, no user id, no cookie token and no raw `token_hash` is ever stored or put on the bus by this
   change: `test_free_text_fields_are_dropped` (U1), `test_marker_is_stored_nowhere` (U2),
   `test_session_ref_is_not_the_token_or_its_hash` (U3), `test_http_actions_carry_a_session_ref_only` (U6).
2. One bus event id is stored at most once: `test_same_event_twice_is_stored_once` (U2).
3. No session reference exists without its key: `test_missing_key_refuses_signed_in_request` (U3),
   `test_missing_key_publishes_without_reference` (U4), `test_ref_without_fingerprint_is_dropped` (U1).
4. A group whose largest per-fingerprint distinct-session count is below 5 is never returned:
   `test_breakdown_suppressed_at_four_sessions`, `test_breakdown_returned_at_five_sessions`,
   `test_null_sessions_never_count`, `test_four_sessions_over_two_keys_stay_suppressed`,
   `test_total_released_while_subgroup_of_four_is_suppressed` (U2), `test_visible_threshold` (U1).
5. A rebuild is all or nothing and repeatable: `test_rebuild_twice_gives_the_same_table`,
   `test_failed_rebuild_leaves_the_previous_table` (U2).
6. The nightly window follows the wall clock, not `AS_OF`: `test_recent_window_ignores_as_of` (U2).
7. Every recorded action publishes one event, and a committed import is published even when its audit write
   fails: U4 tests, `test_audit_failure_still_publishes_the_import` (U5).
8. A newly created worker group sees events published before it existed:
   `test_group_from_start_sees_earlier_events` (U7), `test_worker_group_starts_at_stream_start` (U6).
9. No existing test writes a non-temporary database: the autouse no-database store in
   `test_worker_events.py` and `test_insights_wiring.py` (U6), checked by
   `test_worker_consumer_logs_a_real_event` finding the event in that store.

## Work units

All paths are under `platform/` unless they start with `.env.example` (repository root). Run tests from
`platform/`. No unit installs anything or starts a service.

### U1: insights contract and projection

- **Module:** `platform/modules/insights`
- **Depends on:** none
- **Files:** `modules/insights/contract.py` (additions only, after `:45` and before `health` at `:72`),
  `modules/insights/projection.py` (new), `modules/insights/tests/test_projection.py` (new).
- **Change:**
  - `contract.py`: keep `PLANNED`, the four models, the four view functions and `health()` byte for byte. Add:
    `from contextlib import contextmanager`, `from datetime import datetime`, `from typing import Iterator,
    Literal, Protocol`, `from kernel.events import Event`, `from modules.audit.contract import ActorKind`;
    `MIN_SESSIONS = 5`; `SUMMARY_TZ = "Africa/Tunis"`;
    `CAPTURED_EVENTS: tuple[str, ...]` (the five names of the Approach table, in that order);
    `CaptureOutcome = Literal["stored", "duplicate", "ignored", "rejected"]`;
    `class InsightsUnavailable(RuntimeError)`;
    `class CapturedEvent(BaseModel)`: `event_id: str`, `name: str`, `module: str`, `at: datetime`,
    `target_id: str | None`, `session_ref: str | None`, `session_key_fp: str | None`, `actor_kind: ActorKind`,
    `attrs: dict[str, str | int | bool]`;
    `class CaptureStore(Protocol)`: `def insert_event(self, captured: CapturedEvent) -> bool: ...`;
    `class BreakdownRow(BaseModel)`: `day: date`, `event_name: str`, `dimension: str`, `value: str`,
    `n_events: int`, `n_sessions: int`;
    `class SummaryRebuild(BaseModel)`: `day_from: date`, `day_to: date`, `events: int`, `groups: int`;
    functions that lazily import `modules.insights.service`, as the existing ones do:
    `capture(event: Event) -> CaptureOutcome`,
    `@contextmanager capture_store(store: CaptureStore) -> Iterator[CaptureStore]` (installs it for the
    duration, restores the previous one on exit, also on error),
    `rebuild_summaries(day_from: date, day_to: date) -> SummaryRebuild`,
    `rebuild_recent_summaries(days: int = 7, now: datetime | None = None) -> SummaryRebuild`,
    `breakdowns(day_from: date, day_to: date, event_name: str | None = None) -> list[BreakdownRow]`.
    (`service` gains these in U2; until then they raise `AttributeError`, which nothing in this wave calls.)
  - `projection.py`: `ALLOWLIST` (the Approach table as data), `DIMENSIONS`,
    `project(event: Event) -> CapturedEvent | None`, `visible(rows, min_sessions=MIN_SESSIONS)`, exactly as the
    Approach describes. Pure: no database, no settings read, no key, no logging of values. Closed code sets come
    from `modules.proc_contracts.contract` (`Step`, `TenderStatus`, `AlertLevel`, `AlertStatus`) via
    `typing.get_args`.
- **Tests** (`test_projection.py`, no database):
  - `test_step_recorded_projection` and one per event type: the stored fields and `attrs` equal the expected
    dict exactly (asserting the allowlist tables, not the implementation).
  - `test_free_text_fields_are_dropped`: a marker string placed in `note`, `recorded_by`, `message`, `source`,
    `legal_reference`, `audience`, `flags`, `recorded_at`, an unknown key, and in a closed code field as a
    sentence (`step="... marker ..."`) appears nowhere in `project(...).model_dump_json()`.
  - `test_session_ref_kept_as_received`: a 64-hex reference and an 8-hex fingerprint are stored unchanged,
    `actor_kind` from the payload.
  - `test_ref_without_fingerprint_is_dropped`: a reference with a missing, 7-character or non-hex fingerprint,
    and a 63-character, uppercase or non-hex reference: both fields `None`; `actor_kind` falls back to
    `"system"` when the payload has none.
  - `test_unknown_event_or_wrong_source_is_rejected`, `test_wrong_kinds_are_dropped` (bool as int, 11-char
    date, id with a space, int above `10**9`).
  - `test_every_synthetic_lot_id_is_a_valid_id`: every `id` from `proc_contracts.contract.list_tenders()`
    (synthetic dataset from `conftest.py`) passes the `id` check.
  - `test_visible_threshold`: rows with `n_sessions` 4 omitted, 5 kept, 0 omitted; a total row at 5 and its
    subgroup row at 4 in the same input: only the total is returned.
- **Done when:** `pytest modules/insights -rs` and `lint-imports` are green; `test_contract.py` unchanged and
  green.

### U2: insights storage, capture, rebuild, breakdowns

- **Module:** `platform/modules/insights`
- **Depends on:** U1 (contract models, `CaptureStore`, `projection`)
- **Files:** `modules/insights/migrations/insights_0002_events.py` (new), `modules/insights/store.py` (new),
  `modules/insights/service.py` (append after `:20`; the four stubs stay unchanged),
  `modules/insights/tests/test_store_sql.py` (new), `kernel/tests/test_migrations_all.py` (one entry appended
  after the `guards` entry, before `"public"`, `:43`).
- **Change:**
  - Migration: `revision = "insights_0002"`, `down_revision = "insights_0001"`; creates the two tables of the
    Approach with `schema=SCHEMA`, as a frozen copy of `store.py` (copy `audit_0002_events.py`'s shape);
    `downgrade()` drops both.
  - `store.py`: SQLAlchemy Core `MetaData(schema=SCHEMA)`, `events` and `daily_summary` tables;
    `SqlCaptureStore(engine)` implementing `CaptureStore.insert_event`
    (`pg_insert(...).on_conflict_do_nothing(index_elements=["event_id"]).returning(...)`);
    `tunis_date(engine, now) -> date` (the SQL of the Approach);
    `rebuild(engine, day_from, day_to, dimensions) -> SummaryRebuild` (one `engine.begin()`, advisory lock,
    delete window, insert totals and dimension groups with the per-fingerprint maximum, return counts);
    `read_summary(engine, day_from, day_to, event_name) -> list[BreakdownRow]`. Wrap `SQLAlchemyError` /
    `psycopg.Error` / `OSError` in `InsightsUnavailable` with a message naming the operation, never a value.
    Window bounds are computed in SQL from the dates (`CAST(:d AS date)::timestamp AT TIME ZONE 'Africa/Tunis'`).
  - `service.py`: module global `_installed: CaptureStore | None = None` and the `capture_store` context manager
    body; `capture(event, store=None) -> CaptureOutcome` (`ignored` when the name is not in
    `CAPTURED_EVENTS`; `rejected` when `project` returns `None`, logged with name and id only; otherwise
    `stored` / `duplicate` from the chosen store); `rebuild_summaries`; `rebuild_recent_summaries(days=7,
    now=None, engine=None)` (window from `tunis_date(engine, now or datetime.now(UTC))`, never from
    `get_settings().today()`); `breakdowns` (read then `projection.visible`). Each takes an optional `engine`
    for tests and defaults to `kernel.db.get_engine()`.
  - `test_migrations_all.py`: `"insights": {"alembic_version", "events", "daily_summary"},`
- **Tests** (`test_store_sql.py`, `integration` marker and the `engine` fixture of
  `modules/audit/tests/test_store_sql.py:26-33`; every capture passes `store=SqlCaptureStore(engine)`; each
  session is a synthetic `(ref, fp)` pair of 64 and 8 hex characters):
  - `test_same_event_twice_is_stored_once`: `stored` then `duplicate`, one row.
  - `test_capture_uses_the_installed_store`: inside `capture_store(fake)` with no `store` argument, the event
    reaches `fake` and the temporary database has zero rows; after the block the previous store is restored.
  - `test_marker_is_stored_nowhere`: real-shaped `step_recorded` and `alert_raised` payloads with a marker in
    every free-text field; after capture and a rebuild, `SELECT t::text FROM insights.events t` and the same on
    `daily_summary` do not contain the marker.
  - `test_breakdown_suppressed_at_four_sessions` / `test_breakdown_returned_at_five_sessions`: 4 (then 5)
    distinct references under one fingerprint recording one step each on the same day; the `("all", "")` and
    `("step", <code>)` groups are absent with 4, present with 5 and `n_sessions == 5`.
  - `test_total_released_while_subgroup_of_four_is_suppressed`: 5 sessions on one day, 4 recording step A and
    1 step B: `("all", "")` returned with `n_sessions == 5`; `("step", A)` and `("step", B)` absent; the stored
    `daily_summary` row for `("step", A)` has `n_sessions == 4`.
  - `test_four_sessions_over_two_keys_stay_suppressed`: 4 sessions under fingerprint F1, and the same 4 people
    again under F2 (8 distinct references in all): the group is absent and its stored `n_sessions == 4`.
  - `test_five_sessions_under_one_key_released_beside_another_key`: 5 under F1 and 2 under F2: returned,
    `n_sessions == 5`.
  - `test_null_sessions_never_count`: 4 sessions plus 10 session-less events: suppressed, while `n_events`
    in the stored row is 14.
  - `test_same_session_counted_once`: 5 events from one session: suppressed.
  - `test_rebuild_twice_gives_the_same_table`: full table content identical after two runs.
  - `test_failed_rebuild_leaves_the_previous_table`: make the insert step fail (monkeypatch the group insert
    to raise after the delete): the previous rows are still there and `InsightsUnavailable` is raised.
  - `test_rebuild_touches_only_its_window`: a row on a day outside the window survives unchanged.
  - `test_tunis_day_boundary`: an event at 23:30 UTC is summarised on the next calendar day (UTC+1).
  - `test_window_bounds`: `day_from > day_to` and a 367-day window raise `ValueError`.
  - `test_recent_window_ignores_as_of`: `monkeypatch.setenv("AS_OF", "2020-01-15")` and clear the settings
    cache; `rebuild_recent_summaries(now=2026-11-27T10:00Z, engine=engine)` returns `day_from == 2026-11-20`,
    `day_to == 2026-11-26`; with `now=2026-11-26T23:30Z` (already 27 November in Tunis) the same window; with
    `now` omitted, `day_to` equals `SELECT (now() AT TIME ZONE 'Africa/Tunis')::date - 1` on the same engine,
    not 2020-01-14.
- **Done when:** `pytest modules/insights kernel/tests/test_migrations_all.py -rs` is green with Postgres up,
  and `python -m kernel.migrations upgrade` reaches `insights_0002`.

### U3: identity exposes the session reference

- **Module:** `platform/modules/identity`
- **Depends on:** none
- **Files:** `modules/identity/settings.py` (append a class after `get_identity_settings`, `:26`),
  `modules/identity/contract.py` (add after `current_user`, `:178-181`),
  `modules/identity/adapters/http.py` (add after `session_user`, `:67-80`),
  `modules/identity/tests/test_session_ref.py` (new), `.env.example` (append a block at the end, after `:53`).
- **Change:**
  - `settings.py`: `SessionRefSettings(BaseSettings)` with
    `SettingsConfigDict(env_prefix="", env_file=REPO_ROOT / ".env", extra="ignore")`, one field
    `session_ref_key: SecretStr = SecretStr("")`; property `key_bytes -> bytes | None` (UTF-8 of the stripped
    secret, `None` below 32 characters); `@lru_cache get_session_ref_settings()`. `IdentitySettings` unchanged.
  - `contract.py`: `class SessionRef(BaseModel)` (frozen; `ref`, `key_fp`),
    `class SessionRefKeyMissing(RuntimeError)`, `session_ref(request: Request) -> SessionRef | None` delegating
    lazily to the adapter, docstring: "a keyed reference to the signed-in session for analytics; never the
    cookie token nor the stored session key".
  - `adapters/http.py`: `session_ref(request)`: `session_user(request)` is `None` -> `None`; key missing ->
    raise `SessionRefKeyMissing("SESSION_REF_KEY is missing or shorter than 32 characters")`; else
    `SessionRef(ref=hmac.new(key, hash_token(cookie).encode(), sha256).hexdigest(), key_fp=sha256(key).hexdigest()[:8])`.
  - `.env.example`: a French comment and `SESSION_REF_KEY=` (empty): required, at least 32 characters, never
    committed; without it, actions are recorded but carry no session, so analytics count nothing.
- **Tests** (`test_session_ref.py`, with `modules/identity/testing.py` helpers and a small test route or a
  `Request` built from the client's cookies; key set with `monkeypatch.setenv` and
  `get_session_ref_settings.cache_clear()`):
  `test_signed_in_request_has_a_keyed_reference` (equals `hmac.new(key, token_hash, sha256)` of the memory
  repository's `token_hash`; `key_fp == sha256(key)[:8]`), `test_session_ref_is_not_the_token_or_its_hash`,
  `test_anonymous_request_has_none` (also with no key: no error), `test_invalid_or_expired_cookie_has_none`,
  `test_two_logins_have_two_references`, `test_same_session_same_reference`,
  `test_two_keys_give_two_references_and_two_fingerprints`, `test_missing_key_refuses_signed_in_request`,
  `test_key_of_31_characters_is_refused_and_32_accepted`,
  `test_session_ref_key_is_documented_and_empty` (`^SESSION_REF_KEY=$` in `.env.example`, guarded on
  `REPO_ROOT/.git` as `test_settings_documented.py:12` does).
- **Done when:** `pytest modules/identity -rs` is green; `test_settings_documented.py` unchanged and green.

### U4: proc_contracts publishes acknowledgement and resolution, and carries the session reference

- **Module:** `platform/modules/proc_contracts`
- **Depends on:** U3 (`identity.contract.SessionRef`, `session_ref`, `SessionRefKeyMissing`)
- **Files:** `modules/proc_contracts/service.py` (`record_event :211-223`, `sync_alerts :352-421`,
  `acknowledge_alert :435-455`), `modules/proc_contracts/contract.py` (`record_event :181-185`,
  `acknowledge_alert :326-330`), `modules/proc_contracts/adapters/http.py` (`post_event :47-55`,
  `post_acknowledge :85-97`), `modules/proc_contracts/tests/test_insight_events.py` (new).
- **Change:**
  - `record_event` (service and contract wrapper) gains keyword-only `session: SessionRef | None = None`,
    `actor_kind: ActorKind = "user"` (`SessionRef` from `modules.identity.contract`, `ActorKind` from
    `modules.audit.contract`); the wrapper passes them through. The published payload becomes
    `saved.model_dump(mode="json") | {"session_ref": session.ref if session else None, "session_key_fp":
    session.key_fp if session else None, "actor_kind": actor_kind}`. The returned `RecordedEvent` is unchanged.
  - `acknowledge_alert` (service and contract) gains the same two keyword-only parameters; after the save and
    before `repair_audit_trail`, publish `proc_contracts.alert_acknowledged` with the exact payload of the
    Approach. A refused acknowledgement publishes nothing.
  - `sync_alerts`: record the keys resolved in this run (the resolution loop); in the publish loop, publish
    `proc_contracts.alert_resolved` (exact payload of the Approach) for each saved alert whose key is in that
    set. `alert_raised` payloads gain `None, None, "system"`. `AlertSyncReport.published` keeps counting
    `alert_raised` only, so its meaning and the `daily_alerts` docstring stay true.
  - HTTP adapters: a private helper `_session(request) -> SessionRef | None` calls `identity.session_ref(request)`
    and, on `SessionRefKeyMissing` only, logs one error naming `SESSION_REF_KEY` and returns `None`. Add
    `request: Request` to `post_event` and `post_acknowledge` and pass `session=_session(request),
    actor_kind="user"`. The CLI (`app/cli.py:79`, `:105`) is not changed (`session=None`, `actor_kind="user"`).
- **Tests** (`test_insight_events.py`, in-memory repository as `test_stored_alerts.py` does; subscribe and
  unsubscribe in a fixture; no identity test helper, since modules may import only other modules' contracts):
  `test_acknowledge_publishes_one_event_without_note_or_author` (payload keys equal the specified set exactly,
  note and `by` values absent), `test_refused_acknowledge_publishes_nothing`,
  `test_resolution_publishes_alert_resolved_once` (a second sync publishes no second `alert_resolved`),
  `test_published_count_still_counts_raised_only`, `test_step_recorded_carries_session_ref_and_actor_kind`
  (a given `SessionRef` appears as the two keys; `None` gives two nulls), `test_alert_raised_carries_system_actor`,
  `test_missing_key_publishes_without_reference` (`_session` with `identity.session_ref` monkeypatched to raise
  `SessionRefKeyMissing` returns `None` and logs one record naming the variable; any other exception
  propagates). The existing tests of `test_events.py`, `test_stored_alerts.py`, `test_stored_alerts_sql.py`,
  `test_audit_trail.py` must stay green unchanged.
- **Done when:** `pytest modules/proc_contracts -rs` is green.

### U5: proc_importers publishes the import

- **Module:** `platform/modules/proc_importers`
- **Depends on:** none
- **Files:** `modules/proc_importers/service.py` (`run_import :30-53`, imports `:2-13`),
  `modules/proc_importers/tests/test_import_events.py` (new).
- **Change:** after `run_id` is computed (`:40`) and **before** the audit `_write(...)` at `:41`, publish
  `Event("proc_importers.import_completed", <payload of the Approach>, "proc_importers")` with
  `from kernel.events import Event, bus`. Counts only. A failed import (exception in `replace_all`) publishes
  nothing.
- **Tests:** reuse the `committed` fixture of `tests/test_import_audit.py` (import it into the new file):
  `test_import_publishes_one_event_with_counts_only` (payload equals the specified dict exactly, `run_id`
  equals the audit entry's `details["run_id"]`), `test_failed_import_publishes_nothing`,
  `test_audit_failure_still_publishes_the_import` (patch `audit.record` to raise as `test_import_audit.py:74-91`
  does: `run_import` raises `AuditWriteFailed` and exactly one `import_completed` was published),
  `test_event_is_published_before_the_audit_write` (record the order of `bus.publish` and `audit.record`).
- **Done when:** `pytest modules/proc_importers -rs` is green.

### U7: kernel consumer group with an optional start id

- **Module:** `platform/kernel`
- **Depends on:** none
- **Files:** `kernel/events_redis.py` (`RedisStreamConsumer.__init__ :132-136`, `ensure_group :169-174`),
  `kernel/tests/test_events_redis_start_id.py` (new).
- **Change:** `__init__` gains keyword-only `start_id: Literal["$", "0"] = "$"` (any other value raises
  `ValueError`), stored and used by `ensure_group` in place of the literal `"$"`. Nothing else changes; every
  existing caller keeps `$`.
- **Tests** (`redis` marker, helpers copied from `kernel/tests/test_events_redis.py`, `temporary_stream()`):
  `test_group_from_start_sees_earlier_events` (send A, create the group with `start_id="0"`, send B: polling
  delivers A and B), `test_default_start_id_still_skips_earlier_events` (same with the default: only B),
  `test_group_from_start_is_created_once` (two `ensure_group` calls after events: no error, one group, no
  redelivery of acknowledged entries), `test_invalid_start_id_is_refused`. The existing
  `test_group_sees_only_events_after_creation` stays unchanged and green.
- **Done when:** `pytest kernel/tests/test_events_redis.py kernel/tests/test_events_redis_start_id.py -rs` is
  green with Redis up.

### U6: bus and worker wiring, beat job, end-to-end checks

- **Module:** `platform/app`
- **Depends on:** U1, U2, U3, U4, U5, U7
- **Files:** `app/bus.py` (`start_consumer :50-57`), `app/worker.py` (beat schedule `:22-24`,
  `start_event_consumer :39-47`, `stop_event_consumer :50-57`, new task after `:71`),
  `app/tests/test_worker_events.py` (`_restore_bus` and `_bus_restored` `:28-37`, and the end of
  `test_worker_consumer_logs_a_real_event` `:130-171`), `app/tests/test_insights_wiring.py` (new).
- **Change:**
  - `app/bus.py`: `start_consumer(group, settings=None, *, start_id: Literal["$", "0"] = "$")` passes `start_id`
    to `RedisStreamConsumer`. `connect` is unchanged (other roles keep `$`).
  - `app/worker.py`: a module-level handler `capture_insight(event: Event) -> None` that lazily imports
    `modules.insights.contract` and calls `capture(event)`; it lets `InsightsUnavailable` propagate so the event
    is not acknowledged. `start_event_consumer`: before `start_consumer`, subscribe `capture_insight` to each
    name in `CAPTURED_EVENTS`; call `event_bus.start_consumer("worker", start_id="0")`; in memory mode
    unsubscribe them as the logger is. `stop_event_consumer` unsubscribes them too.
    Beat entry `"insights-nightly-summaries": {"task": "insights.nightly_summaries", "schedule": crontab(hour=2, minute=30)}`;
    task `@celery.task(name="insights.nightly_summaries") def nightly_summaries() -> dict` returning
    `rebuild_recent_summaries().model_dump(mode="json")` (no argument: the window comes from the wall clock).
  - `test_worker_events.py`: a file-local `_NoDbStore` (a list-backed `CaptureStore`); `_bus_restored` wraps
    every test in `insights.capture_store(_NoDbStore())`; `_restore_bus` also unsubscribes `capture_insight` from
    every captured name; `test_worker_consumer_logs_a_real_event` additionally asserts the store received one
    `CapturedEvent` for the sent event id and that its dump does not contain the marker.
- **Tests** (`test_insights_wiring.py`, with the same autouse `capture_store(_NoDbStore())` fixture):
  - `test_beat_runs_nightly_summaries`: the beat entry names `insights.nightly_summaries` at 02:30.
  - `test_nightly_task_rebuilds_the_recent_window`: monkeypatch the contract's `rebuild_recent_summaries`;
    `nightly_summaries.run()` calls it once with no argument and returns its dump.
  - `test_insight_handlers_subscribed_before_consumer_and_removed_on_stop`: monkeypatch
    `event_bus.start_consumer` to record the handlers subscribed at call time and its keyword arguments, and to
    return a fake consumer; then `stop_event_consumer()` leaves no `capture_insight` subscription.
  - `test_worker_group_starts_at_stream_start`: from the previous recording, `start_id == "0"`; and
    `app.bus.start_consumer("x", <redis settings>, start_id="0")` with `RedisStreamConsumer` monkeypatched in
    `app.bus` passes `start_id="0"`, while the default passes `"$"`.
  - `test_http_actions_carry_a_session_ref_only`: with `SESSION_REF_KEY` set (monkeypatch and
    `get_session_ref_settings.cache_clear()`), the `signed_in_client` pattern and the in-memory repository of
    `app/tests/test_api_stored_alerts.py:11-29`, record a step and acknowledge an alert through HTTP; the
    captured bus events carry `session_ref` equal to `identity.session_ref` for that session, not the cookie
    value and not `hash_token(cookie)`, `session_key_fp` of 8 hex, `actor_kind == "user"`; each event passed to
    `insights.projection.project` yields a `CapturedEvent` whose dump contains neither the acknowledgement note,
    nor the user id, nor the cookie, nor its hash.
  - `test_http_actions_without_key_still_record`: with `SESSION_REF_KEY` empty, the same two calls succeed
    (2xx) and their events carry `session_ref is None`.
  - `test_capture_handler_propagates_unavailable`: inside `capture_store(<store raising InsightsUnavailable>)`,
    `capture_insight` on a captured event raises (so the Redis consumer leaves it pending).
- **Done when:** `pytest app -rs` and `lint-imports` are green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U3, U5, U7 | No dependency. Files: `modules/insights/*` (U1); `modules/identity/*` and `.env.example` (U3); `modules/proc_importers/*` (U5); `kernel/events_redis.py` and a new kernel test (U7). Disjoint. |
| 2 | U2, U4 | U2 needs U1; U4 needs U3. Files: new `modules/insights/*` files and `service.py`, plus `kernel/tests/test_migrations_all.py` (U2); `modules/proc_contracts/*` (U4). Disjoint from each other; no wave-1 file is edited again. |
| 3 | U6 | Needs every other unit; only `app/` files. |

Shared-file check: `.env.example` only U3; `kernel/tests/test_migrations_all.py` only U2;
`modules/insights/contract.py` only U1 (U2 implements in `service.py`); `app/bus.py` and `app/worker.py` only
U6; `pyproject.toml` and `README.md` untouched.

## Test strategy

The plan states the allowlist and the payloads as tables; U1 tests the allowlist against those tables, U4 and
U5 test the payloads against the same tables, and U6 runs the real HTTP publishers into the real projection, so
a drift between publisher and allowlist fails a test instead of silently dropping fields. The privacy rule is
tested at three points: publisher (U3 and U6: no token or token hash in the payload), projection (U1: every
free-text field dropped) and storage (U2: a text scan of every stored row). The threshold is tested pure
(U1) and through SQL (U2) at 4 and 5, per subgroup, with null sessions, a repeated session and two keys.

Commands, from `platform/`: `lint-imports`, `pytest -rs` (Postgres and Redis up, as CI does). U2's tests carry
the `integration` marker and need Postgres; U7's tests and one existing U6 test carry the `redis` marker. CI
provides both, and with `AFI_TESTS_FORBID_SKIPS=1` a missing service fails the run rather than skipping. No
test needs AFI's data files. No test writes a non-temporary database: U2 uses `temporary_database()`, every
test that can run the capture handler installs a no-database store, and memory mode (the test default) never
leaves the handler subscribed.

## Edge cases

- The same bus event delivered twice (reclaim, a failure of the logger handler, the stream replay on first
  group creation): stored once.
- An event for a captured name with a missing or wrongly typed target: stored with `target_id = null`.
- A reference without a valid fingerprint, or a malformed reference: stored with no session; never counts.
- `SESSION_REF_KEY` missing or under 32 characters: HTTP actions are recorded and published with no session,
  one error logged per action naming the variable.
- Key rotation (new `SESSION_REF_KEY`): references and fingerprints change; a person active under both keys
  counts once per key, and the threshold takes the larger of the two, so rotation never raises a count.
- A sync that resolves an alert, then a second sync: one `alert_resolved`, not two.
- An acknowledgement refused (already acknowledged, resolved, no author): no event.
- The import's audit write fails after `replace_all` committed: the event is already published.
- An event whose UTC time is late evening: summarised on the next Tunis day.
- An empty window (no events): the rebuild deletes the window's rows and inserts none; `groups == 0`.
- A late event arriving after its day was summarised: picked up by the next nightly run (7-day window).
- `AS_OF` pinned to an old date: the nightly window still ends at yesterday by the Tunis wall clock.
- Two rebuilds at once (manual run during the nightly job): serialised by the advisory lock.
- The worker group lost and recreated: retained entries replay from `0`; deduplicated.
- The import run twice on the same data: two events (two actions), same `run_id` target.

## Project rules

- **Numbers from code.** Counts and session counts are SQL aggregates; the threshold is a constant. No model
  is involved anywhere in this change.
- **Humans decide.** Nothing is sent, notified or approved; acknowledgement stays the human action it was, and
  the new event only reports it.
- **Data protection.** No free text, no names, no user id, no cookie token and no raw session id are stored or
  added to the bus by this change; only allowlisted codes, ids, counts and dates, and a keyed reference with
  its key fingerprint. No model call, so `inference` is not involved. The key lives in `.env` only.
- **Citations.** Not touched: insights stores no legal text (`legal_reference` is dropped).
- **Languages.** No user-facing text is added; the `.env.example` comment is in French as the file is.
- **Module boundaries.** insights imports `kernel.events`, `kernel.db`, `kernel.config`, `modules.audit.contract`
  and `modules.proc_contracts.contract` only; proc_contracts imports `modules.identity.contract` (already does)
  and `modules.audit.contract` (already does); kernel imports no module. `app/worker.py` imports the insights
  contract lazily, as it does proc_contracts'.

## Interaction surface

- **Event consumers.** `step_recorded` and `alert_raised` gain three keys. Subscribers today: the worker logger
  (`app/worker.py:29-31`, logs no payload) and tests reading `payload["lot_id"]` / `payload["change"]`
  (`proc_contracts/tests/test_events.py:40`, `test_stored_alerts.py:89,172`, `app/tests/test_entry_points.py:40`,
  `app/tests/test_worker_events.py:91-92`); none compares the whole payload. The two new proc_contracts names
  are not `alert_raised`, so tests counting `alert_raised` are unaffected.
- **Contract signatures.** `proc_contracts.contract.record_event` and `acknowledge_alert` gain keyword-only
  parameters with defaults; callers `app/cli.py:79,105` and `adapters/http.py` keep working.
  `identity.contract` gains `SessionRef`, `SessionRefKeyMissing`, `session_ref`; no existing function changes.
- **HTTP routes.** `post_event` and `post_acknowledge` gain a `Request` parameter (FastAPI injects it; the
  route shape is unchanged). Existing tests calling them (`app/tests/test_api.py:116-121`,
  `test_api_stored_alerts.py:41-55`, `test_session_actor.py:32,40`, `test_access.py:18-19,176-177`) run without
  `SESSION_REF_KEY` and keep passing: the action is recorded with no session.
- **Kernel.** `RedisStreamConsumer` gains a keyword with the old default; `app.bus.start_consumer` too. Only the
  worker passes `"0"`; api and voice keep `$`.
- **Schema.** Two new tables in `insights`, migration `insights_0002`; `EXPECTED_RELATIONS` gains one entry; no
  cross-schema key.
- **Roles.** No route is added; capture and summaries run in the worker. `breakdowns` has no HTTP route yet;
  the dashboard issues (#74, #36) will add routes and their access rules in `app/access.py`.
- **Events and jobs.** The worker gains five handlers and one beat job. In memory transport (tests,
  single-process local runs) nothing is captured, as with any worker handler today.
- **Screens.** None.
- **#10 (merged as PR #107).** It added the `retrieval` entry of `kernel/tests/test_migrations_all.py`; U2 adds
  one entry after the `guards` entry. This plan does not touch `README.md`.

## Risks and open questions

- Non-blocking: when `SESSION_REF_KEY` is missing, HTTP actions proceed without a session reference (logged)
  instead of being refused. This is the planner's reading of "fail closed" for a publisher: identity never
  emits an unkeyed reference, and an event without a reference releases nothing. If the decision-maker wants
  the actions refused instead, only U4's `_session` helper and `test_http_actions_without_key_still_record`
  change, and every existing HTTP test that records a step would then need the key set.
- Non-blocking: on a deployment where the `worker` group already exists, insights captures from deployment
  onward; events the worker acknowledged before are not replayed. On a fresh deployment the retained stream
  (at most `EVENTS_MAXLEN` entries) is replayed once.
- Non-blocking: the dead-letter stream keeps refused payloads, which still carry the publisher's free-text
  fields (as today for any event); only the session part is now keyed.
- Non-blocking: `health()` stays `stub` (the view functions are still stubs, and `test_contract.py` asserts
  it). The dashboard issues switch it.
- Non-blocking: no retention period for `insights.events` is defined. A follow-up issue should set it.
- Non-blocking: the README still calls insights "ébauche"; its views are still stubs. Left as is.
- Open blocker issues: none (#3 and #4 are closed).

## Verification

1. From `platform/`: `lint-imports`, then `pytest -rs` with Postgres and Redis up.
2. `docker compose up`; set `SESSION_REF_KEY` (32 or more characters) in `.env`; sign in with
   `POST /auth/login` (curl with a cookie jar), then call `POST /lots/{lot_id}/events` and
   `POST /alerts/{alert_id}/acknowledge` with that cookie (the web app has no write controls for these yet);
   `celery -A app.worker call insights.nightly_summaries`; then in `psql`
   `SELECT name, target_id, session_ref IS NOT NULL, session_key_fp, attrs FROM insights.events ORDER BY at DESC LIMIT 5;`
   shows the actions with codes only, and `SELECT * FROM insights.daily_summary;` shows the groups.
3. Regression signals after merge: `daily_alerts` stops publishing `alert_raised`, worker logs
   `event handler failed ... capture_insight`, dead-letter entries for `proc_contracts.*`, or the error naming
   `SESSION_REF_KEY` in the API log.

## Out of scope

- The dashboard view functions (`expiry_watchlist`, `portfolio_status`, `bottlenecks`, `plan_vs_reality`)
  and their routes and screens (#74, #36).
- Events of modules not built yet (Dalila search, legal assistant, scheduling): each publishes in its own issue
  and adds its allowlist entry to `projection.ALLOWLIST`.
- A retention job for `insights.events`, and an HTTP route for `breakdowns`.
- Evaluation sets (tracked under ops).

## Design review

Round 1 on Codex (`gpt-6.1-sol`, effort `max`): audit **SOUND WITH FIXES**, red team **SOUND WITH FIXES**.
The decision-maker ruled on the findings ("Ruling after audit round 1" on the issue); no second round runs.

Audit findings:

- *major, committed imports can leave no event* (publish after the fallible audit write). **Fixed** (ruling 1):
  U5 publishes before `_write`; `test_audit_failure_still_publishes_the_import` and
  `test_event_is_published_before_the_audit_write`.
- *major, nightly summaries pinned to an old window* (`today()` honours `AS_OF`). **Fixed** (ruling 5): the
  window comes from the Tunis wall clock, computed in SQL from an injectable `now`;
  `test_recent_window_ignores_as_of` sets `AS_OF` to 2020 and does not mock the window computation.
- *major, an existing Redis test becomes an unisolated database writer* (`test_worker_events.py:130-171`).
  **Fixed** (ruling 7): `CaptureStore` protocol and `capture_store` context manager (U1, U2); an autouse
  no-database store in `test_worker_events.py` and `test_insights_wiring.py` (U6); the existing test now asserts
  the event reached that store.
- *major, threshold tests do not distinguish subgroups from totals.* **Fixed** (ruling 4):
  `test_total_released_while_subgroup_of_four_is_suppressed` (U2) and a mixed input in `test_visible_threshold`
  (U1); the stored subgroup row must hold 4, so copying the total's count fails.
- *minor, non-replayable is not unlinkable* (`token_hash` on the bus). **Fixed** (ruling 2): identity computes
  `session_ref`, an HMAC of `token_hash` under `SESSION_REF_KEY`; only the reference and the key fingerprint
  travel; insights holds no key. `INSIGHTS_SESSION_KEY`, `modules/insights/settings.py`, `InsightsKeyMissing`
  and the insights documentation test are removed from the plan.
- *minor, U1 exceeds the touch budget* (six files). Accepted by ruling 8, and moot: with the key moved to
  identity, U1 now touches three files.
- *minor, manual verification assumes absent web controls.* **Fixed** (ruling 8): Verification step 2 uses the
  HTTP routes.

Red team findings:

- *major, key changes inflate distinct sessions.* **Fixed** (ruling 3): `n_sessions` is the largest distinct
  count under one key fingerprint, stored per group; `test_four_sessions_over_two_keys_stay_suppressed` and
  `test_five_sessions_under_one_key_released_beside_another_key` (U2). The projection drops a reference with
  no valid fingerprint, so an unattributed reference cannot form its own bucket.
- *major, audit failure hides a committed import.* Same as the audit's first finding; fixed in U5.
- *major, first worker start skips queued actions* (group created at `$`). **Fixed** (ruling 6): new unit U7
  adds an optional `start_id` (`"$"` by default, or `"0"`) to `RedisStreamConsumer` with its own tests;
  `app.bus.start_consumer` passes it through and the worker uses `"0"` (U6,
  `test_worker_group_starts_at_stream_start`). Replay is safe through event-id deduplication. Group creation
  lives in `kernel/events_redis.py`, so `kernel/events.py` is not touched.
- *minor, session lookup key replicated into Redis.* Same as the audit's minor finding; fixed in U3 and U4.

Planner changes beyond the findings:

- The branch was rebased onto `origin/main` at `5b2872d` (#10 merged); line references were re-checked on the
  rebased tree. U2's `test_migrations_all.py` edit is one entry appended after `guards`.
- Publisher-side failure mode: identity's `session_ref` raises `SessionRefKeyMissing` (it fails closed and
  never emits an unkeyed value); the proc_contracts HTTP adapters catch only that error and record the action
  with no session, logged. Refusing procurement actions over an analytics key was judged disproportionate, and
  it would have forced the key into every existing HTTP test. Recorded as a non-blocking question.
- `SESSION_REF_KEY` is read by a separate `SessionRefSettings` class, so the `IDENTITY_` settings and their
  seven-field documentation test (which also checks `README.md`) stay unchanged; U3 carries its own
  documentation test for the new variable.
- The Tunis day for the window is computed in SQL because `tzdata` is not a dependency and no module uses
  `zoneinfo`.
- Rejected: a separate `insights` consumer group in the worker. The bus has one group per role
  (`app/bus.py:50-57`); a second group would add a second consumer thread to the worker for one module, wider
  than the ruling's "optional start-id parameter".
