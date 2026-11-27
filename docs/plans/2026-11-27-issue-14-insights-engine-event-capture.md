# Insights engine: event capture, schema, nightly summaries, privacy rule

- **Issue:** #14 (kata `x4sz`)
- **Status:** Draft
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/insights`, `platform/modules/identity`, `platform/modules/proc_contracts`, `platform/modules/proc_importers`, `platform/app` (worker), `platform/kernel/tests/test_migrations_all.py` (one line), `.env.example`
- **Plan item:** D1-13, R1-11 (engine part only) · phase 1 · wave 1
- **Base:** `origin/main` at `800baf9`
- **Date:** 2026-11-27

## Context

The insights dashboards (Rassed R1-11 and R1-17, Dalila D1-14) need a record of what people and jobs did,
built from day one so the phase-2 views have history. Issue #14 asks for the engine, not the views: modules
publish structured events, insights stores them in its own schema, a worker job rebuilds a nightly summary
table, and a breakdown is shown only when at least 5 distinct sessions are in it. No message text is stored.

The decision-maker ruled on scope before planning (issue comment 7226474210): capture goes through the event
bus; insights stores an allowlisted projection only; the session key is an HMAC of the identity session id
with a key from `.env` that fails closed; worker and import events have no session and never count toward
the threshold; the threshold is 5, tested at 4 and 5; one Celery beat job rebuilds a day window in one
transaction, idempotently; capture is deduplicated on the bus event id. The four dashboard view stubs in the
insights contract stay unchanged (they belong to #74 and #36).

The repository is public: tests use synthetic lots and markers, never AFI rows.

## Current state

Event bus:

- `platform/kernel/events.py:35-41`: `Event(name, payload, source, at, id)`; `id` is `uuid4().hex`, `at` is
  timezone-aware UTC. No actor, session or target field. The envelope is `{v, id, name, source, at, payload}`
  (`:53-69`).
- `platform/kernel/events.py:142-159`: `deliver` runs exact-name handlers, then `"*"`; a raising handler is
  logged by name, id and class and counted as failed, never propagated.
- `platform/kernel/events.py:165-176`: memory mode runs handlers synchronously in the publisher; with a
  transport, `publish` only sends and runs no handler.
- `platform/kernel/events_redis.py:205-225`: an entry is acknowledged only when every handler of the role
  succeeded; otherwise it is reclaimed after 60 s and dead-lettered to `<stream>:dead` after 5 failures. One
  consumer group per role (api, worker, voice, cli publish-only).
- `platform/app/bus.py:7-9`: subscribe before starting the consumer, or the event is acknowledged unhandled.
- `platform/app/worker.py:22-24`: beat schedule holds only `rassed-daily-alerts`.
  `:39-47` `start_event_consumer` subscribes `log_received_event` on `"*"` then starts the `worker` consumer,
  unsubscribing in memory mode; `:50-57` `stop_event_consumer` undoes it; `:66-72` task
  `proc_contracts.daily_alerts` lazily imports the proc_contracts contract.
- `platform/app/api.py:34-38` and `platform/app/voice.py:17` subscribe no handler; `platform/app/cli.py:175-176`
  attaches the transport publish-only (`connected("cli", consume=False)`), so CLI publishes reach the worker.

Publishers (the only two `bus.publish` calls outside tests):

- `platform/modules/proc_contracts/service.py:221`, in `record_event` (`:211-224`): `proc_contracts.step_recorded`
  with payload `RecordedEvent.model_dump(mode="json")` (`contract.py:166-178`): `id`, `lot_id`, `step`, `on`,
  `previous`, `recorded_by` (a user id), `recorded_at`, `correction`, `note` (free text), `status_before`,
  `status_after`, `flags`.
- `platform/modules/proc_contracts/service.py:407-412`, in `sync_alerts` (`:352-421`):
  `proc_contracts.alert_raised` with `StoredAlert.model_dump(mode="json") | {"change": ...}`
  (`contract.py:248-269`). `change` is `raised`, `level_changed` or `seen_again`. **Correction to the ruling's
  wording:** `alert_level_changed` and `alert_seen_again` are not separate bus events; they are
  `alert_raised` with that `change` value (they exist only as audit actions). The payload carries free text:
  `message` (French), `source`, `legal_reference`, `audience`, `flags`.
- `platform/modules/proc_contracts/service.py:398-402`: resolution happens inside `sync_alerts`, system-only,
  and is not published. `AlertSyncReport.published` counts `alert_raised` only (`:407-412`, returned at `:417`).
- `platform/modules/proc_contracts/service.py:435-453`: `acknowledge_alert(alert_id, by, note, repo, now)`
  publishes nothing. Contract wrapper `contract.py:326-330`; HTTP `adapters/http.py:85-98` passes `user.id`;
  CLI `app/cli.py:79` passes a free `--by` string.
- `platform/modules/proc_importers/service.py:30-53`: `run_import` commits through
  `proc_contracts.replace_all`, writes one audit entry with counts only (`:41-52`), publishes nothing. Only
  caller is the CLI.

Identity:

- `platform/modules/identity/adapters/http.py:67-80`: `session_user(request)` reads the session cookie,
  calls `contract.authenticate(token)`, caches the user on `request.state.identity_user`.
- `platform/modules/identity/contract.py:178-181`: `current_user(request)` is the dependency other routers use.
  `User` carries no session field.
- `platform/modules/identity/passwords.py:47`: `hash_token(token)` is unkeyed SHA-256. The sessions table key is
  `token_hash` (`adapters/sql.py:49-55`); there is no other session id. So **the identity session id is the
  stored token hash**, not the cookie token.

Insights:

- `platform/modules/insights/contract.py:11-12`: `SCHEMA`, `PLANNED`; models `:15-45`; view stubs
  `expiry_watchlist :48-51`, `portfolio_status :54-57`, `bottlenecks :60-63`, `plan_vs_reality :66-69`;
  `health :72-73` returns `stub_health`.
- `platform/modules/insights/service.py:4-20`: every function raises `NotImplementedError`.
- `platform/modules/insights/migrations/insights_0001_schema.py`: creates the schema only; its docstring
  reserves `insights_0002` for this work.
- `platform/modules/insights/tests/test_contract.py`: asserts `health().status == "stub"` and that
  `expiry_watchlist()` raises `NotImplementedError`. Both must keep passing.

Prior art to copy:

- `platform/modules/audit/adapters/sql.py:65-81`: SQLAlchemy Core tables under `MetaData(schema=SCHEMA)`,
  `engine or get_engine()`, `pg_insert(...).on_conflict_do_nothing(index_elements=[...]).returning(...)`, and a
  `_migrated()` wrapper turning `UndefinedTable` into a readable error.
- `platform/modules/audit/migrations/audit_0002_events.py`: migration as a frozen copy of the tables.
- `platform/modules/audit/contract.py:26`: `ActorKind = Literal["user", "agent", "api_client", "system"]`.
- `platform/modules/identity/settings.py:10-23`: per-module `BaseSettings` with prefix and `REPO_ROOT/.env`,
  `SecretStr`, `lru_cache` getter. `modules/identity/tests/test_settings_documented.py` checks `.env.example`.
- `platform/modules/audit/tests/test_store_sql.py:26-33`: per-file `engine` fixture with
  `temporary_database()`, `guarded_engine`, `migrations.upgrade(engine=eng)`, and
  `pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), ...)]`.
- `platform/app/tests/test_entry_points.py:17-40`: Celery tasks are tested by calling `.run()`;
  `platform/app/tests/test_api_stored_alerts.py:41-44`: HTTP tests with `client`, `signed_in`, `repo` fixtures
  (memory identity, in-memory proc_contracts repository).

Tests and gates:

- `platform/kernel/tests/test_migrations_all.py:33-44`: `EXPECTED_RELATIONS` must list every new table, in the
  same change.
- `platform/app/tests/test_schema_isolation.py`: a module may not name another module's schema.
- `platform/app/tests/test_architecture.py:10`: runs `lint-imports`; `pyproject.toml:58-85` allows
  `modules.** -> modules.*.contract` only.
- `platform/app/tests/test_worker_events.py:28-31`: `_restore_bus` unsubscribes only `log_received_event`.
- CI (`.github/workflows/tests.yml`, job `platform`) starts Postgres and Redis, sets
  `AFI_TESTS_FORBID_SKIPS=1`; any skip without the `afi_data` marker fails the run.

**What does not exist:**

- No module subscribes to the bus; the only subscriber is the worker's logger.
- No session or actor kind in any event; no request-scoped context (no `ContextVar` anywhere); services receive
  plain `by` / `recorded_by` strings.
- No identity function returning the session id of a request.
- No bus event for alert acknowledgement, alert resolution or the AFI import.
- No insights table, store, Celery task, beat entry, settings class or HMAC key setting.
- No environment notion (`APP_ENV`, "production") anywhere in the platform.
- No shared migrated-database fixture; each integration test file defines its own.

## Approach

**Capture.** Each owning module publishes its own action with a payload that already omits nothing it used to
carry, plus two new keys: `session_id` (the identity session id, or `null`) and `actor_kind` (audit's
`ActorKind`). The HTTP adapters obtain the session id from a new identity contract function
`session_id(request)` and pass it explicitly through the service call; no request context is introduced.
Insights subscribes in the **worker only** (one consumer group, so a captured event is processed once per
delivery), with one handler per exact event name, registered before the worker consumer starts.

Events captured (`insights.contract.CAPTURED_EVENTS`):

| Event | Publisher | Target id | Session |
| --- | --- | --- | --- |
| `proc_contracts.step_recorded` (exists, gains 2 keys) | `record_event` (HTTP, CLI) | `lot_id` | HTTP: session id; CLI: null |
| `proc_contracts.alert_raised` (exists, gains 2 keys) | `sync_alerts` | `str(id)` | null, `system` |
| `proc_contracts.alert_acknowledged` (new) | `acknowledge_alert` (HTTP, CLI) | `str(alert_id)` | HTTP: session id; CLI: null |
| `proc_contracts.alert_resolved` (new) | `sync_alerts` | `str(alert_id)` | null, `system` |
| `proc_importers.import_completed` (new) | `run_import` (CLI) | `run_id` | null, `system` |

New payloads, exactly (JSON mode):

- `proc_contracts.alert_acknowledged`: `{"alert_id": int, "lot_id": str, "milestone": str, "level": AlertLevel, "session_id": str | None, "actor_kind": ActorKind}`. No `by`, no `note`.
- `proc_contracts.alert_resolved`: `{"alert_id": int, "lot_id": str, "milestone": str, "level": AlertLevel, "session_id": None, "actor_kind": "system"}`.
- `proc_importers.import_completed`: `{"run_id": str, "as_of": "YYYY-MM-DD", "regenerated_from_raw": bool, "tender_lots": int, "plan_items": int, "reapplied_steps": int, "conflicts": int, "orphan_events": int, "session_id": None, "actor_kind": "system"}`.
- `step_recorded` and `alert_raised` keep every existing key and add `session_id` and `actor_kind`
  (`alert_raised`: always `None`, `"system"`).

**Projection (the privacy rule).** `modules/insights/projection.py` is pure. `project(event, key)` returns a
`CapturedEvent` or `None` (rejected). It keeps: `event_id = event.id`, `name`, `module = event.source`, `at`,
`target_id`, `session_key`, `actor_kind`, and `attrs`, a dict built **only** from a per-event allowlist of
`field -> kind`. Kinds and their checks:

- `code`: a string in a closed set (from `proc_contracts.contract` literals via `typing.get_args`, or a set
  written in the allowlist), or, for open codes (`milestone`, `rule_id`), matching `^[a-z0-9_]{1,64}$`;
- `id`: a string matching `^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$` (no spaces, so no sentence fits);
- `int`: an `int` that is not a `bool`, `|v| <= 10**9`;
- `bool`; `date`: a string that `date.fromisoformat` accepts and that is exactly 10 characters;
- `count`: the `len()` of a list (used for `flags`), never its content.

A value that fails its kind is dropped (the key is absent from `attrs`); a key not on the allowlist is dropped.
The allowlist:

| Event | `target_id` from | `attrs` |
| --- | --- | --- |
| `step_recorded` | `lot_id` (id) | `step` (code, `Step`), `on` (date), `previous` (date), `correction` (bool), `status_before`, `status_after` (code, `TenderStatus`), `n_flags` (count of `flags`) |
| `alert_raised` | `id` (int, as str) | `lot_id` (id), `n` (int), `milestone` (code), `level` (code, `AlertLevel`), `change` (code, {raised, level_changed, seen_again}), `due` (date), `days_left` (int), `kind` (code, {legal, contractual, internal, recommendation}), `rule_status` (code, {active, to_confirm, inactive}), `rule_id` (code), `status` (code, `AlertStatus`) |
| `alert_acknowledged`, `alert_resolved` | `alert_id` (int, as str) | `lot_id` (id), `milestone` (code), `level` (code, `AlertLevel`) |
| `import_completed` | `run_id` (id) | `as_of` (date), `regenerated_from_raw` (bool), `tender_lots`, `plan_items`, `reapplied_steps`, `conflicts`, `orphan_events` (int) |

`target_id` is `None` when its source fails its kind. The event is rejected (`None`, logged by name and id
only) when `event.name` is not in `CAPTURED_EVENTS` or `event.source` differs from the name's prefix.
`actor_kind` is the payload value when it is in `ActorKind`, else `"user"` if a session key was derived, else
`"system"`.

**Session key.** `session_key = HMAC-SHA256(INSIGHTS_SESSION_KEY, session_id).hexdigest()`, computed in the
projection; the raw `session_id` is never stored. `session_id` counts only when it is a non-empty `str` of at
most 256 characters; anything else is `None`. The key is read by `modules/insights/settings.py`
(`InsightsSettings`, prefix `INSIGHTS_`, `session_key: SecretStr`); fewer than 32 characters counts as missing.
**Fail closed, everywhere:** projecting an event that carries a usable `session_id` while the key is missing
raises `InsightsKeyMissing`; nothing is stored, the worker does not acknowledge the event, and it is
redelivered, then dead-lettered. Events with no session need no key and are stored. Rejected alternative: a
development fallback key gated on an environment flag; the platform has no environment notion, and inventing
one for one module would widen the issue. The worker logs one error at startup when the key is missing.

**Storage.** Migration `insights_0002_events` creates:

- `insights.events`: `event_id text PRIMARY KEY` (1 to 64 chars), `name text NOT NULL`, `module text NOT NULL`,
  `at timestamptz NOT NULL`, `target_id text NULL`, `session_key char(64) NULL`, `actor_kind text NOT NULL`,
  `attrs jsonb NOT NULL DEFAULT '{}'`, `captured_at timestamptz NOT NULL DEFAULT now()`; index on `(name, at)`.
- `insights.daily_summary`: `day date`, `event_name text`, `dimension text`, `value text`, `n_events int`,
  `n_sessions int`; primary key `(day, event_name, dimension, value)`. No timestamp column, so two rebuilds of
  the same data produce identical rows.

Capture is `INSERT ... ON CONFLICT (event_id) DO NOTHING RETURNING event_id`: `stored` or `duplicate`. A
database error raises `InsightsUnavailable` (so the event is redelivered).

**Summaries.** A day is the Africa/Tunis calendar day (the Celery timezone, `app/worker.py:21`), computed in
SQL (`(at AT TIME ZONE 'Africa/Tunis')::date`), so no Python time-zone data is needed. A group is
`(day, event_name, dimension, value)`; for every event name there is a total group `("all", "")`, plus one group
per value of each dimension listed in `projection.DIMENSIONS`:
`step_recorded: (step, status_after)`, `alert_raised: (change, milestone, level)`,
`alert_acknowledged: (milestone, level)`, `alert_resolved: (milestone,)`, `import_completed: ()`.
`n_events = count(*)`, `n_sessions = count(DISTINCT session_key)` (nulls ignored by SQL).
`rebuild_summaries(day_from, day_to)` runs, in **one** `engine.begin()` transaction:
`pg_advisory_xact_lock(hashtext('insights_daily_summary'))`, `DELETE` the window, `INSERT ... SELECT` the
groups of events whose Tunis day is in the window. Days outside the window are untouched. The window must have
`day_from <= day_to` and span at most 366 days (`ValueError` otherwise).
`rebuild_recent_summaries()` rebuilds the 7 days ending yesterday (`get_settings().today()`), to absorb late or
redelivered events. Celery task `insights.nightly_summaries` runs it at 02:30 Africa/Tunis from the beat
schedule.

**Threshold.** `breakdowns(day_from, day_to, event_name=None)` reads summary rows and returns only those with
`n_sessions >= MIN_SESSIONS` (5), through the pure function `projection.visible(rows)`. Smaller groups are
omitted, not rounded, and no count of omitted groups is returned. Groups are per day; no function adds
`n_sessions` across days (distinct sessions are not additive).

Rules later work relies on, each with its test:

1. No free text and no raw session id is ever stored: `test_marker_is_stored_nowhere` (U2) and
   `test_free_text_fields_are_dropped` (U1).
2. One bus event id is stored at most once: `test_same_event_twice_is_stored_once` (U2).
3. A missing key never stores a session event and never stores an unkeyed session:
   `test_missing_key_refuses_session_event` (U1, U2).
4. A group with fewer than 5 distinct non-null sessions is never returned:
   `test_breakdown_suppressed_at_four_sessions`, `test_breakdown_returned_at_five_sessions`,
   `test_null_sessions_never_count` (U1 pure, U2 SQL).
5. A rebuild is all or nothing and repeatable: `test_rebuild_twice_gives_the_same_table`,
   `test_failed_rebuild_leaves_the_previous_table` (U2).
6. Every recorded action publishes one event: U4 and U5 tests, and `test_http_actions_carry_the_session_id` (U6).

## Work units

All paths are under `platform/` unless they start with `.env.example` (repository root). Run tests from
`platform/`. No unit installs anything or starts a service.

### U1: insights contract, projection, settings

- **Module:** `platform/modules/insights`
- **Depends on:** none
- **Files:** `modules/insights/contract.py` (additions only, after `:45` and before `health` at `:72`),
  `modules/insights/projection.py` (new), `modules/insights/settings.py` (new),
  `modules/insights/tests/test_projection.py` (new), `modules/insights/tests/test_settings_documented.py` (new),
  `.env.example` (append an insights block after the `IDENTITY_` block, `:24-32`).
- **Change:**
  - `contract.py`: keep `PLANNED`, the four models, the four view functions and `health()` byte for byte. Add:
    `from datetime import datetime`, `from typing import Literal`, `from kernel.events import Event`,
    `from modules.audit.contract import ActorKind`;
    `MIN_SESSIONS = 5`; `SUMMARY_TZ = "Africa/Tunis"`;
    `CAPTURED_EVENTS: tuple[str, ...]` (the five names of the Approach table, in that order);
    `CaptureOutcome = Literal["stored", "duplicate", "ignored", "rejected"]`;
    `class InsightsKeyMissing(RuntimeError)`, `class InsightsUnavailable(RuntimeError)`;
    `class CapturedEvent(BaseModel)`: `event_id: str`, `name: str`, `module: str`, `at: datetime`,
    `target_id: str | None`, `session_key: str | None`, `actor_kind: ActorKind`,
    `attrs: dict[str, str | int | bool]`;
    `class BreakdownRow(BaseModel)`: `day: date`, `event_name: str`, `dimension: str`, `value: str`,
    `n_events: int`, `n_sessions: int`;
    `class SummaryRebuild(BaseModel)`: `day_from: date`, `day_to: date`, `events: int`, `groups: int`;
    functions that lazily import `modules.insights.service`, as the existing ones do:
    `capture(event: Event) -> CaptureOutcome`,
    `rebuild_summaries(day_from: date, day_to: date) -> SummaryRebuild`,
    `rebuild_recent_summaries(days: int = 7) -> SummaryRebuild`,
    `breakdowns(day_from: date, day_to: date, event_name: str | None = None) -> list[BreakdownRow]`,
    `session_key_configured() -> bool`. (`service` gains these in U2; until then they raise
    `AttributeError`, which nothing in this wave calls.)
  - `settings.py`: `InsightsSettings(BaseSettings)` with
    `SettingsConfigDict(env_prefix="INSIGHTS_", env_file=REPO_ROOT / ".env", extra="ignore")`, one field
    `session_key: SecretStr = SecretStr("")`; property `key_bytes -> bytes | None` (UTF-8 of the stripped
    secret, `None` below 32 characters); `@lru_cache get_insights_settings()`.
  - `projection.py`: `ALLOWLIST` (the Approach table as data), `DIMENSIONS`, `session_key(session_id, key)`,
    `project(event: Event, key: bytes | None) -> CapturedEvent | None`, `visible(rows, min_sessions=MIN_SESSIONS)`,
    exactly as the Approach describes. Pure: no database, no settings read, no logging of values. Closed code
    sets come from `modules.proc_contracts.contract` (`Step`, `TenderStatus`, `AlertLevel`, `AlertStatus`)
    via `typing.get_args`.
  - `.env.example`: a French comment and `INSIGHTS_SESSION_KEY=` (empty), saying it is required, at least 32
    characters, never committed, and that without it events carrying a session are refused.
- **Tests** (`test_projection.py`, no database):
  - `test_step_recorded_projection` and one per event type: the stored fields and `attrs` equal the expected
    dict exactly (asserting the allowlist, not the implementation).
  - `test_free_text_fields_are_dropped`: a marker string placed in `note`, `recorded_by`, `message`, `source`,
    `legal_reference`, `audience`, `flags`, `recorded_at`, an unknown key, and in a closed code field as a
    sentence (`step="... marker ..."`) appears nowhere in `project(...).model_dump_json()`.
  - `test_raw_session_id_is_not_kept`: the session id string is absent from the dump; `session_key` equals
    `hmac.new(key, sid.encode(), sha256).hexdigest()`; two keys give two different session keys.
  - `test_missing_key_refuses_session_event`: `key=None` with a session id raises `InsightsKeyMissing`;
    `key=None` with `session_id=None` projects with `session_key=None`, `actor_kind="system"`.
  - `test_key_shorter_than_32_characters_counts_as_missing` (31 vs 32 characters, through `InsightsSettings`).
  - `test_unknown_event_or_wrong_source_is_rejected`, `test_wrong_kinds_are_dropped` (bool as int, 11-char
    date, id with a space, int above `10**9`).
  - `test_every_synthetic_lot_id_is_a_valid_id`: every `id` from `proc_contracts.contract.list_tenders()`
    (synthetic dataset from `conftest.py`) passes the `id` check.
  - `test_visible_threshold`: rows with `n_sessions` 4 omitted, 5 kept, 0 omitted.
  - `test_settings_documented.py::test_every_insights_setting_is_documented`: each `INSIGHTS_<FIELD>` appears
    as `^NAME=` in `.env.example` (copy the guards of `modules/identity/tests/test_settings_documented.py`,
    without the README part).
- **Done when:** `pytest modules/insights -rs` and `lint-imports` are green; `test_contract.py` unchanged and
  green.

### U2: insights storage, capture, rebuild, breakdowns

- **Module:** `platform/modules/insights`
- **Depends on:** U1 (contract models, `projection`, `settings`)
- **Files:** `modules/insights/migrations/insights_0002_events.py` (new), `modules/insights/store.py` (new),
  `modules/insights/service.py` (append after `:20`; the four stubs stay unchanged),
  `modules/insights/tests/test_store_sql.py` (new), `kernel/tests/test_migrations_all.py` (one inserted line
  after the `"inference"` entry at `:39`).
- **Change:**
  - Migration: `revision = "insights_0002"`, `down_revision = "insights_0001"`; creates the two tables of the
    Approach with `schema=SCHEMA`, as a frozen copy of `store.py` (copy `audit_0002_events.py`'s shape);
    `downgrade()` drops both.
  - `store.py`: SQLAlchemy Core `MetaData(schema=SCHEMA)`, `events` and `daily_summary` tables;
    `insert_event(engine, captured) -> bool` (`pg_insert(...).on_conflict_do_nothing(index_elements=["event_id"]).returning(...)`);
    `rebuild(engine, day_from, day_to, dimensions) -> SummaryRebuild` (one `engine.begin()`, advisory lock,
    delete window, insert totals and dimension groups, return counts); `read_summary(engine, day_from, day_to,
    event_name) -> list[BreakdownRow]`. Wrap `SQLAlchemyError` / `psycopg.Error` / `OSError` in
    `InsightsUnavailable` with a message naming the operation, never a value. Window bounds are computed in SQL
    from the dates (`CAST(:d AS date)::timestamp AT TIME ZONE 'Africa/Tunis'`).
  - `service.py`: `capture(event, engine=None, settings=None) -> CaptureOutcome` (`ignored` when the name is
    not in `CAPTURED_EVENTS`; `rejected` when `project` returns `None`, logged with name and id only; otherwise
    `stored` / `duplicate`); `rebuild_summaries`, `rebuild_recent_summaries` (window `[today-7, today-1]` from
    `get_settings().today()`), `breakdowns` (read then `projection.visible`), `session_key_configured()`. Each
    takes an optional `engine` for tests and defaults to `kernel.db.get_engine()`.
  - `test_migrations_all.py`: `"insights": {"alembic_version", "events", "daily_summary"},`
- **Tests** (`test_store_sql.py`, `integration` marker and the `engine` fixture of
  `modules/audit/tests/test_store_sql.py:26-33`; settings passed explicitly with a 32-character key):
  - `test_same_event_twice_is_stored_once`: `stored` then `duplicate`, one row.
  - `test_marker_is_stored_nowhere`: real-shaped `step_recorded` and `alert_raised` payloads with a marker in
    every free-text field and the raw session id; after capture and a rebuild, `SELECT t::text FROM
    insights.events t` and the same on `daily_summary` contain neither the marker nor the raw session id.
  - `test_missing_key_refuses_session_event`: raises `InsightsKeyMissing`, zero rows; a session-less event is
    stored.
  - `test_breakdown_suppressed_at_four_sessions` / `test_breakdown_returned_at_five_sessions`: 4 (then 5)
    distinct session ids recording one step each on the same day; the `("all", "")` and `("step", <code>)`
    groups are absent with 4, present with 5 and `n_sessions == 5`.
  - `test_null_sessions_never_count`: 4 sessions plus 10 session-less events: suppressed, while `n_events`
    in the stored row is 14.
  - `test_same_session_counted_once`: 5 events from one session: suppressed.
  - `test_rebuild_twice_gives_the_same_table`: full table content identical after two runs.
  - `test_failed_rebuild_leaves_the_previous_table`: make the insert step fail (monkeypatch the group insert
    to raise after the delete): the previous rows are still there and `InsightsUnavailable` is raised.
  - `test_rebuild_touches_only_its_window`: a row on a day outside the window survives unchanged.
  - `test_tunis_day_boundary`: an event at 23:30 UTC is summarised on the next calendar day (UTC+1).
  - `test_window_bounds`: `day_from > day_to` and a 367-day window raise `ValueError`.
- **Done when:** `pytest modules/insights kernel/tests/test_migrations_all.py -rs` is green with Postgres up,
  and `python -m kernel.migrations upgrade` reaches `insights_0002`.

### U3: identity exposes the session id

- **Module:** `platform/modules/identity`
- **Depends on:** none
- **Files:** `modules/identity/contract.py` (add after `current_user`, `:178-181`),
  `modules/identity/adapters/http.py` (add after `session_user`, `:67-80`),
  `modules/identity/tests/test_session_id.py` (new).
- **Change:** contract `session_id(request: Request) -> str | None`: "the identity session id of a signed-in
  request: the stored key of the session (a hash of the cookie token), never the token itself; None when nobody
  is signed in". Implementation in the adapter: `session_user(request)` is `None` -> `None`; else
  `passwords.hash_token(request.cookies[SESSION_COOKIE])`. No new state, no new table.
- **Tests:** with `modules/identity/testing.py` helpers (`use_memory_identity`, `signed_in_client`) and a small
  test route or a direct `Request` built from the client's cookies:
  `test_signed_in_request_has_the_stored_session_id` (equals the memory repository's `token_hash` and differs
  from the cookie value), `test_anonymous_request_has_none`, `test_invalid_or_expired_cookie_has_none`,
  `test_two_logins_have_two_session_ids`.
- **Done when:** `pytest modules/identity -rs` is green.

### U4: proc_contracts publishes acknowledgement and resolution, and carries the session

- **Module:** `platform/modules/proc_contracts`
- **Depends on:** U3 (`identity.session_id`)
- **Files:** `modules/proc_contracts/service.py` (`record_event :211-224`, `sync_alerts :352-421`,
  `acknowledge_alert :435-453`), `modules/proc_contracts/contract.py` (`record_event :181-185`,
  `acknowledge_alert :326-330`), `modules/proc_contracts/adapters/http.py` (`post_event :47-56`,
  `post_acknowledge :85-98`), `modules/proc_contracts/tests/test_insight_events.py` (new).
- **Change:**
  - `record_event` (service and contract) gains keyword-only `session_id: str | None = None`,
    `actor_kind: ActorKind = "user"` (`ActorKind` from `modules.audit.contract`); the published payload becomes
    `saved.model_dump(mode="json") | {"session_id": session_id, "actor_kind": actor_kind}`. The returned
    `RecordedEvent` is unchanged.
  - `acknowledge_alert` (service and contract) gains the same two keyword-only parameters; after the save and
    before `repair_audit_trail`, publish `proc_contracts.alert_acknowledged` with the exact payload of the
    Approach. A refused acknowledgement publishes nothing.
  - `sync_alerts`: record the keys resolved in this run (the loop at `:398-402`); in the publish loop, publish
    `proc_contracts.alert_resolved` (exact payload of the Approach) for each saved alert whose key is in that
    set. `alert_raised` payloads gain `"session_id": None, "actor_kind": "system"`. `AlertSyncReport.published`
    keeps counting `alert_raised` only, so its meaning and the `daily_alerts` docstring stay true.
  - HTTP adapters: add `request: Request` to `post_event` and `post_acknowledge` and pass
    `session_id=identity.session_id(request), actor_kind="user"`. The CLI (`app/cli.py:79`, `:105`) is not
    changed: its calls keep `session_id=None`, `actor_kind="user"`.
- **Tests** (`test_insight_events.py`, in-memory repository as `test_stored_alerts.py` does; subscribe and
  unsubscribe in a fixture):
  `test_acknowledge_publishes_one_event_without_note_or_author` (payload keys equal the specified set exactly,
  note and `by` values absent), `test_refused_acknowledge_publishes_nothing`,
  `test_resolution_publishes_alert_resolved_once` (a second sync publishes no second `alert_resolved`),
  `test_published_count_still_counts_raised_only`, `test_step_recorded_carries_session_and_actor_kind`,
  `test_alert_raised_carries_system_actor`. The existing tests of `test_events.py`, `test_stored_alerts.py`,
  `test_stored_alerts_sql.py`, `test_audit_trail.py` must stay green unchanged.
- **Done when:** `pytest modules/proc_contracts -rs` is green.

### U5: proc_importers publishes the import

- **Module:** `platform/modules/proc_importers`
- **Depends on:** none
- **Files:** `modules/proc_importers/service.py` (`run_import :30-53`, imports `:2-13`),
  `modules/proc_importers/tests/test_import_events.py` (new).
- **Change:** after the audit `_write(...)` at `:41-52` and before `return result`, publish
  `Event("proc_importers.import_completed", <payload of the Approach>, "proc_importers")` with
  `from kernel.events import Event, bus`. Counts only; a failed import (exception before the audit write)
  publishes nothing.
- **Tests:** reuse the `committed` fixture of `tests/test_import_audit.py` (import it into the new file):
  `test_import_publishes_one_event_with_counts_only` (payload equals the specified dict exactly, `run_id`
  equals the audit entry's `details["run_id"]`), `test_failed_import_publishes_nothing`.
- **Done when:** `pytest modules/proc_importers -rs` is green.

### U6: worker wiring, beat job, end-to-end checks

- **Module:** `platform/app`
- **Depends on:** U1, U2, U4, U5
- **Files:** `app/worker.py` (beat schedule `:22-24`, `start_event_consumer :39-47`, `stop_event_consumer
  :50-57`, new task after `:72`), `app/tests/test_worker_events.py` (`_restore_bus :28-31` only),
  `app/tests/test_insights_wiring.py` (new).
- **Change:**
  - Add a module-level handler `capture_insight(event: Event) -> None` that lazily imports
    `modules.insights.contract` and calls `capture(event)`; it lets `InsightsKeyMissing` and
    `InsightsUnavailable` propagate so the event is not acknowledged.
  - `start_event_consumer`: before `start_consumer("worker")`, subscribe `capture_insight` to each name in
    `insights.contract.CAPTURED_EVENTS`; if `session_key_configured()` is false, log one error naming the
    variable `INSIGHTS_SESSION_KEY`, never a value. In memory mode, unsubscribe them as the logger is.
    `stop_event_consumer` unsubscribes them too.
  - Beat entry `"insights-nightly-summaries": {"task": "insights.nightly_summaries", "schedule": crontab(hour=2, minute=30)}`;
    task `@celery.task(name="insights.nightly_summaries") def nightly_summaries() -> dict` returning
    `rebuild_recent_summaries().model_dump(mode="json")`.
  - `_restore_bus`: also unsubscribe `capture_insight` from every captured name.
- **Tests** (`test_insights_wiring.py`):
  - `test_beat_runs_nightly_summaries`: the beat entry names `insights.nightly_summaries` at 02:30.
  - `test_nightly_task_rebuilds_the_recent_window`: monkeypatch the contract's `rebuild_recent_summaries`;
    `nightly_summaries.run()` calls it once and returns its dump.
  - `test_insight_handlers_subscribed_before_consumer_and_removed_on_stop`: monkeypatch
    `event_bus.start_consumer` to record which handlers are subscribed at call time and to return a fake
    consumer; then `stop_event_consumer()` leaves no `capture_insight` subscription.
  - `test_http_actions_carry_the_session_id`: with the `client` / `signed_in` / `repo` pattern of
    `app/tests/test_api_stored_alerts.py`, record a step and acknowledge an alert through HTTP; the captured bus
    events carry `session_id` equal to `identity.session_id` for that session (not the cookie value) and
    `actor_kind == "user"`; each event passed to `insights.projection.project` with a test key yields a
    `CapturedEvent` whose dump contains neither the acknowledgement note, nor the user id, nor the raw
    session id.
  - `test_capture_handler_propagates_refusal`: with no key, `capture_insight` on a session event raises
    (so the Redis consumer leaves it pending).
- **Done when:** `pytest app -rs` and `lint-imports` are green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U3, U5 | No dependency; insights, identity and proc_importers files are disjoint (`.env.example` only in U1) |
| 2 | U2, U4 | U2 needs U1's contract and projection; U4 needs U3's `identity.session_id`; insights vs proc_contracts files, plus one line in `kernel/tests/test_migrations_all.py` owned by U2 only |
| 3 | U6 | Needs U1, U2 (contract functions to call), U4 and U5 (real payloads in the end-to-end test); only `app/` files |

## Test strategy

The plan states the allowlist and the payloads as tables; U1 tests the allowlist against those tables, U4 and
U5 test the payloads against the same tables, and U6 runs the real HTTP publishers into the real projection, so
a drift between publisher and allowlist fails a test instead of silently dropping fields. The privacy rule is
tested twice: pure (U1, every field dropped from the projection) and stored (U2, a text scan of every stored
row). The threshold is tested pure at 4/5 (U1) and through SQL at 4/5 with null and repeated sessions (U2).

Commands, from `platform/`: `lint-imports`, `pytest -rs` (Postgres and Redis up, as CI does). U2's tests carry
the `integration` marker and need Postgres; CI provides it, and with `AFI_TESTS_FORBID_SKIPS=1` a missing
database fails the run rather than skipping. No test needs AFI's data files (the synthetic dataset from
`conftest.py` is enough). Redis delivery semantics (pending, reclaim, dead letter) are already covered by
`kernel/tests/test_events_redis_delivery.py`; U6 only proves the insights handler raises on refusal, which is
what those semantics act on.

## Edge cases

- The same bus event delivered twice (reclaim, a failure of the logger handler): stored once.
- An event for a captured name with a missing or wrongly typed target: stored with `target_id = null`.
- A sync that resolves an alert, then a second sync: one `alert_resolved`, not two.
- An acknowledgement refused (already acknowledged, resolved, no author): no event.
- An event whose UTC time is late evening: summarised on the next Tunis day.
- An empty window (no events): the rebuild deletes the window's rows and inserts none; `groups == 0`.
- A late event arriving after its day was summarised: picked up by the next nightly run (7-day window).
- A group with exactly 5 distinct sessions: returned; with 4: absent; with 4 sessions and many system events:
  absent.
- The key set but shorter than 32 characters: treated as missing.
- Two rebuilds at once (manual run during the nightly job): serialised by the advisory lock.
- The import run twice on the same data: two events (two actions), same `run_id` target.

## Project rules

- **Numbers from code.** Counts and session counts are SQL aggregates; the threshold is a constant. No model
  is involved anywhere in this change.
- **Humans decide.** Nothing is sent, notified or approved; acknowledgement stays the human action it was, and
  the new event only reports it.
- **Data protection.** No free text, no names, no user id and no raw session id are stored; only allowlisted
  codes, ids, counts and dates, and a keyed hash of the session. No model call, so `inference` is not involved.
  The HMAC key lives in `.env` only.
- **Citations.** Not touched: insights stores no legal text (`legal_reference` is dropped).
- **Languages.** No user-facing text is added; the `.env.example` comment is in French as the file is.
- **Module boundaries.** insights imports `kernel.events`, `kernel.db`, `kernel.config`, `modules.audit.contract`
  and `modules.proc_contracts.contract` only; proc_contracts imports `modules.identity.contract` (already does)
  and `modules.audit.contract` (already does). `app/worker.py` imports the insights contract lazily, as it does
  proc_contracts'.

## Interaction surface

- **Event consumers.** `step_recorded` and `alert_raised` gain two keys. Subscribers today: the worker logger
  (`app/worker.py:29-31`, logs no payload) and tests reading `payload["lot_id"]` / `payload["change"]`
  (`proc_contracts/tests/test_events.py:40`, `test_stored_alerts.py:89,172`, `app/tests/test_entry_points.py:40`);
  none compares the whole payload. The two new proc_contracts names are not `alert_raised`, so tests counting
  `alert_raised` are unaffected.
- **Contract signatures.** `proc_contracts.contract.record_event` and `acknowledge_alert` gain keyword-only
  parameters with defaults; callers `app/cli.py:79,105` and `adapters/http.py:51,91` keep working.
  `identity.contract` gains `session_id`; no existing function changes.
- **Schema.** Two new tables in `insights`, migration `insights_0002`; `EXPECTED_RELATIONS` updated; no
  cross-schema key (`test_schema_isolation.py` passes because insights names only its own schema).
- **Roles.** No route is added; capture and summaries run in the worker. `breakdowns` has no HTTP route yet;
  the dashboard issues (#74, #36) will add routes and their access rules in `app/access.py`.
- **Events and jobs.** The worker gains five handlers and one beat job. The API and voice roles subscribe
  nothing new. In memory transport (tests, single-process local runs) nothing is captured, as with any worker
  handler today.
- **Screens.** None.
- **Open PR for #10.** It touches `kernel/tests/test_migrations_all.py` and `README.md`. U2 adds one line to the
  former, placed after the `"inference"` entry, away from where a `retrieval` entry would go; this plan does
  not touch `README.md`.

## Risks and open questions

- Non-blocking: the identity session id (a SHA-256 of the cookie token) travels in bus payloads, so it sits in
  the Redis stream and, for refused events, in the dead-letter stream. It is not a credential (the server
  hashes the presented cookie), and insights stores only its HMAC. Proceeding on that; a per-purpose
  derivation in identity is the follow-up if the decision-maker wants none on the bus.
- Non-blocking: the key fails closed in every environment, not only production, because the platform has no
  environment notion. Local stacks must set `INSIGHTS_SESSION_KEY`, or session events dead-letter (logged by
  name and id).
- Non-blocking: `health()` stays `stub` (the view functions are still stubs, and `test_contract.py` asserts
  it). The dashboard issues switch it.
- Non-blocking: no retention period for `insights.events` is defined. Proceeding without one; a follow-up
  issue should set it.
- Non-blocking: the README still calls insights "ébauche" (`README.md:30,223`); its views are still stubs, and
  editing those lines risks a conflict with #10. Left as is.
- Open blocker issues: none (#3 and #4 are closed).

## Verification

1. From `platform/`: `lint-imports`, then `pytest -rs` with Postgres and Redis up.
2. `docker compose up`; set `INSIGHTS_SESSION_KEY` in `.env`; sign in, record a step and acknowledge an alert
   in the web app; `celery -A app.worker call insights.nightly_summaries`; then in `psql`
   `SELECT name, target_id, session_key IS NOT NULL, attrs FROM insights.events ORDER BY at DESC LIMIT 5;`
   shows the actions with codes only, and `SELECT * FROM insights.daily_summary;` shows the groups.
3. Regression signals after merge: `daily_alerts` stops publishing `alert_raised`, worker logs
   `event handler failed ... capture_insight`, or dead-letter entries for `proc_contracts.*`.

## Out of scope

- The dashboard view functions (`expiry_watchlist`, `portfolio_status`, `bottlenecks`, `plan_vs_reality`)
  and their routes and screens (#74, #36).
- Events of modules not built yet (Dalila search, legal assistant, scheduling): each publishes in its own issue
  and adds its allowlist entry to `projection.ALLOWLIST`.
- A retention job for `insights.events`, and an HTTP route for `breakdowns`.
- Evaluation sets (tracked under ops).

## Design review

To be filled in by the planner after the Codex audit and red team.
