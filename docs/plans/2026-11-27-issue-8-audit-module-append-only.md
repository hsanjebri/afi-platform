# Audit module: append-only trail of who, what, sources, calculation and validation

- **Issue:** #8 (kata `65z1`)
- **Status:** Draft
- **Kind / product:** foundations · platform
- **Modules touched:** `platform/modules/audit` (built from the stub), `platform/modules/proc_contracts` (writes
  entries), `platform/modules/proc_importers` (writes entries), `platform/app` (route, CLI), `platform/kernel`
  (one setting, one test inventory line), `platform/conftest.py`, `README.md`, `.env.example`
- **Plan item:** S1-07 · phase 1 · wave 1
- **Date:** 2026-11-27
- **Base:** `origin/main` at `141f033`. Branch `issue-8-audit-module-append-only`, worktree
  `AFI-wt/issue-8-audit-module-append-only`.
- **Scope ruling:** issue comment 7219601337 (decision-maker, posted before planning). Summarized in Context.

## Context

Every rule in `CLAUDE.md` that protects AFI ("facts from code", "humans decide", "cite the article and version")
needs a trail somebody can read after the fact: who did what, on which record, from which sources, with which
calculation and which code or rule version, and which person confirmed it. The `audit` module was declared for
that purpose by #2, but only its contract exists. Its service raises `NotImplementedError`, and its schema holds
nothing but the Alembic version table.

The scope ruling fixes the boundaries. Identity (#7, still open) is not a prerequisite: `actor` stays an opaque id
string with `actor_kind`, with no foreign key to identity tables. #8 delivers the module itself: an append-only
table in schema `audit` (migration `audit_0002`) on which UPDATE, DELETE and TRUNCATE are refused **by the
database**, the three contract functions, a read-only API route, and health reporting a real status. Each entry
renders as one readable line. A human-confirmed (BF18) action recorded without a `validation` block is refused.
"Demo scenarios" means the actions that exist on `main` today; modules not yet built write their own entries in
their own issues. Personal data is never copied into `details`: entries reference records by id.

The outcome: every state-changing action that exists today leaves an entry: acknowledging an alert, the daily
alert sync, recording a confirmed life-cycle step, and the AFI import. Anyone can list those entries over the API
or the CLI, one line each, and nobody can rewrite them through SQL.

## Current state

All paths are relative to `platform/` in the worktree (`origin/main` at `141f033`).

**The audit module (stub):**

- `modules/audit/contract.py:13-14`: `SCHEMA = 'audit'`, `PLANNED = ['record', 'get_event', 'list_events']`.
- `modules/audit/contract.py:16-17`: `ActorKind = Literal["user", "agent", "api_client", "system"]`,
  `SourceKind = Literal["article", "rule", "document", "record", "web", "model"]`.
- `modules/audit/contract.py:20-31`: `SourceRef(kind, ref, version)`. An article must carry a version, and a
  version must not be blank.
- `modules/audit/contract.py:34-38`: `Calculation(name, version, inputs, output)`.
- `modules/audit/contract.py:41-45`: `Validation(by, at: AwareDatetime, decision: confirmed|rejected, comment)`.
- `modules/audit/contract.py:48-63`: `AuditEvent(id: str|None, at, actor, actor_kind, module, action, target: str,
  sources, calculation, validation, details)`. `target` has no `min_length` (:55). The `human_confirmed` property
  (:61-63) is true only when a validation with `decision == "confirmed"` exists.
- Nothing in the model or the service refuses a BF18 action that has no validation. As defined, the
  `human_confirmed` property cannot even be true without one, so the rule must hinge on the action, not on that
  property.
- `modules/audit/contract.py:66-82`: `record`, `get_event` and `list_events(target=None, *, module=None,
  limit=100)` lazily import `modules.audit.service`.
- `modules/audit/contract.py:85-86`: `health()` returns `stub_health(...)`.
- `modules/audit/service.py:1-17`: every function calls `_planned()`, which raises `NotImplementedError`.
- `modules/audit/migrations/audit_0001_schema.py`: the root revision only creates the schema. Its docstring says
  the tables come "as `audit_0002` and later".
- `modules/audit/tests/test_contract.py:18` (`test_health_reports_stub`) and `:31`
  (`test_every_planned_function_is_a_stub`) assert the stub. Both break once the module is built. The model tests
  at `:36-71` stay valid.

**Platform conventions to follow:**

- `kernel/health.py:6`: `HealthStatus = Literal["ok", "degraded", "down", "stub"]`. There is no `up`; the
  ruling's "health `up`" means `ok`, as the built modules report it.
- `modules/proc_contracts/service.py:446-454`: real health tries the store. It returns `ok` with counts, or
  `down` with `details={"error": type(e).__name__}` ("error type only: messages can carry connection strings").
- `modules/proc_contracts/service.py:28-33`: `repository()` picks the JSON or SQL adapter from settings. The
  service functions take an injectable `repo`.
- `modules/proc_contracts/adapters/sql.py`: SQLAlchemy Core `Table`s on `MetaData(schema=SCHEMA)`.
  `SqlRepository(engine=None)` falls back to `kernel.db.get_engine()` (`kernel/db.py:9-13`). Writes go through
  `with self.engine.begin()`.
- `modules/proc_contracts/migrations/proc_contracts_0002_alerts.py`: the pattern for a table migration.
  `op.create_table(..., schema=SCHEMA)`, `_JSON = sa.JSON().with_variant(JSONB(), "postgresql")`,
  `sa.DateTime(timezone=True)`, named indexes, and a downgrade that drops in reverse order.
- `kernel/migrations` (`owners()`, shared `env.py`): one Alembic history per module, one head each,
  `transactional_ddl=True`.
- There is no trigger, RULE, function, GRANT or REVOKE in any migration today. This plan sets the first
  append-only precedent.
- `kernel/tests/test_migrations_all.py:33-38`: the per-schema `EXPECTED_RELATIONS`, which today maps `audit` to
  `{"alembic_version"}`.
  - `:70-73`: only relkinds `r, p, v, m, f` are inventoried. Sequences, functions and triggers are not, so the
    trigger function adds no inventory entry. The new table must be added.
- `app/tests/test_schema_isolation.py:27`: SQL-looking literals (starting with CREATE, SELECT and the like) in
  module code must not name another module's schema. Literals that name `audit.` inside `modules/audit` are
  fine.
- `kernel/config.py:65-76`: `Settings`, with flat fields read by `validation_alias` (for example
  `events_transport` at :72). `get_settings()` is cached with `@lru_cache` (:116-117).
- `conftest.py:20-24`: the suite forces `AS_OF`, `RASSED_TENDER_SOURCE=json` and `EVENTS_TRANSPORT=memory` so a
  developer `.env` cannot change test behaviour.
- `modules/proc_contracts/tests/test_stored_alerts_sql.py:17-30`: the DB test pattern.
  - `pytestmark = [pytest.mark.integration, skipif(not db_available())]`.
  - The fixture runs `temporary_database()`, then `guarded_engine(url)`, then `migrations.upgrade(engine=eng)`.
  - `kernel/testing.py:117,160` hold these helpers.
- CI (`.github/workflows/tests.yml`) starts PostgreSQL and Redis with `docker compose up -d --wait`, sets
  `AFI_TESTS_FORBID_SKIPS=1` and runs `lint-imports` then `pytest -rs`. DB tests run in CI, and a skip there
  fails the job.
- `pyproject.toml` `[tool.importlinter]`: an independence contract over all modules, with
  `ignore_imports = ["modules.** -> modules.*.contract"]`. `proc_contracts` and `proc_importers` may import
  `modules.audit.contract` and nothing else of audit. Their tests live inside their modules, so they cannot import
  `modules.audit.service` either.

**The actions that exist on `main` today (the "demo scenarios"):**

- `modules/proc_contracts/service.py:426-442` `acknowledge_alert(alert_id, by, note, repo, now)`.
  - It refuses a blank `by` and an unknown, resolved or already acknowledged alert before any write.
  - It writes status and history with `repo.save_alerts(...)` at :442.
  - It publishes no bus event.
  - Callers: API `POST /alerts/{alert_id}/acknowledge` (`modules/proc_contracts/adapters/http.py:76-88`, actor
    `body.by`, client-supplied) and CLI `rassed ack --by` (`app/cli.py:62-70`).
- `modules/proc_contracts/service.py:346-408` `sync_alerts(as_of, repo)`.
  - It refuses a day earlier than the last sync (:350-353).
  - It saves the changes at :398 (`saved = repo.save_alerts(changes)`) and publishes `alert_raised` only for
    raised, seen-again and level-changed alerts (:400-405).
  - Resolutions are counted but not published.
  - History entries are stamped `_day_stamp(as_of)`, an aware UTC midnight (:327-329), and carry `by=None`.
  - Caller: the worker task `proc_contracts.daily_alerts` (`app/worker.py:66-72`), with no actor.
- `modules/proc_contracts/service.py:206-217` `record_event(event, as_of, repo)`.
  - This is the human step confirmation (BF18).
  - `check_request` (:110-117) refuses `confirmed=False` and a blank `recorded_by`. It saves at :215 and
    publishes `proc_contracts.step_recorded` at :216.
  - Callers: API `POST /lots/{lot_id}/events` (`http.py:44-48`, actor `body.recorded_by`) and CLI
    `record-step --by --confirm` (`app/cli.py:88-97`).
- `modules/proc_importers/service.py:25-32` `run_import(from_raw)`.
  - It reads the clean files and calls `contracts.replace_all` (writes lots and plan items).
  - It returns an `ImportReport` (`modules/proc_importers/contract.py:13-20`; `conflicts` and `orphan_events` are
    lists).
  - Caller: CLI `import-afi` only.
- Everything else on `main` is a read or a pure computation (lists, risk, schedule, what-if, penalty). Writing an
  audit entry for reads is not asked for.

**The API and CLI:**

- `app/api.py:11-13,31-33`: module routers are imported from `modules/<m>/adapters/http.py` and mounted with
  `include_router` and no prefix.
- `app/api.py:16-20`: `MODULES` already lists `audit`. `:47-49` registers `/health/{name}`.
- `app/api.py:52-56`: `/health` is `degraded` when any module is `down` or `degraded`.
- `app/tests/test_api.py:26` asserts `/health` is `ok` under the test settings, so audit health must be `ok`
  under the test configuration.
- No route has an auth dependency (identity is a stub). A 404 is `HTTPException(404, ...)`.
- `app/cli.py:100-151`: argparse subcommands with lazy contract imports, French output, and exit code 2 on
  refusal.

**What does not exist:**

- No audit table, adapter, store selector or memory store. There is no `audit_0002`.
- No append-only mechanism anywhere in the database (no trigger, rule or revoke), and no per-module database role.
  Every module connects as the same user.
- No enforcement of "BF18 action needs a validation".
- No one-line renderer for an `AuditEvent`.
- No audit route, no audit CLI command, and no screen. `web/` is placeholders only.
- No caller of `modules.audit.contract` anywhere.
- No transaction that spans two modules. A proc_contracts write and an audit write are two commits.
- No authenticated actor. `by` and `recorded_by` are free text sent by the client, and the worker and the import
  have no actor at all.
- No kernel clock or id helper, and no code or rule-catalogue version other than the package version
  (`afi-platform 0.1.0`, `pyproject.toml:6-7`).

## Approach

Build the module along the same lines as `proc_contracts`. The contract carries the models, the pure checks and
the line renderer. The service picks a store and enforces the rules. There are two adapters: SQL for real runs,
and memory for the test suite and for running without a database. The table is append-only through database
triggers. Existing actions call `modules.audit.contract.record` right after their own write commits.

**Rules this change guarantees.** Each rule has a named test.

1. **Append-only in the database.** On `audit.events`, any UPDATE, DELETE or TRUNCATE statement fails with
   SQLSTATE `42501`, whoever issues it through SQL, and the row is unchanged afterwards. The table is protected by
   statement-level `BEFORE UPDATE OR DELETE` and `BEFORE TRUNCATE` triggers that raise. They fire even when no row
   matches. Test: `modules/audit/tests/test_store_sql.py::test_update_delete_truncate_are_refused` (U2).
2. **No mutation path in code.** The store protocol has `append`, `get`, `list` and `ping` only, and the contract
   exposes `record`, `get_event` and `list_events` only. The memory store hands out copies, so mutating a returned
   event never changes what is stored. Tests: `test_service.py::test_returned_event_is_a_copy` (U1) and
   `test_api_audit.py::test_audit_routes_are_read_only` (U3).
3. **BF18 refusal.** `record` raises `AuditRejected`, and stores nothing, when `requires_validation(event.action)`
   is true and `event.validation is None`.
   - `requires_validation(action)` is true when `action` is in `CONFIRMATION_ACTIONS` (exactly
     `{"proc_contracts.step_recorded", "human.confirmed"}`), or when the last dot-separated segment of `action` is
     one of `awarded`, `approved`, `signed`, `notified`, `paid` or `confirmed`.
   - Tests: `test_contract.py::test_requires_validation_boundaries` and
     `test_service.py::test_bf18_action_without_validation_is_refused_and_not_stored` (U1).
4. **No personal data in `details`.** `record` raises `AuditRejected` when any key of `details`, at any nesting
   depth and compared case-insensitively, is in `FORBIDDEN_DETAIL_KEYS`. Exactly:
   `{"name", "full_name", "first_name", "last_name", "phone", "telephone", "email", "cin", "rne", "address",
   "awardee", "bidder", "bidders", "note", "comment", "message"}`.
   - Free-text notes are never copied. Callers record `has_note: bool` instead.
   - Tests: `test_contract.py::test_forbidden_detail_keys_nested_and_case_insensitive` (U1), and one test per
     caller in U4 and U5 that checks a note is not copied.
5. **One line per entry.** `render_line(event, lang="fr"|"ar")` returns a string with no control character, a
   newline included. It contains the time (UTC), actor kind and actor, action, target, sources (with versions),
   calculation (name and version), and validation (or its absence).
   - Test: `test_render.py::test_line_is_single_line_even_with_newlines_in_fields` (U1), plus a golden test of the
     exact French and Arabic lines.
6. **No action reports success without its audit entry.** In every wired caller the audit write happens after the
   action's own write has committed. If `record` raises, the exception propagates to the caller after one
   `logger.exception` line carrying action and target (never details). The action's state change stays committed;
   the caller does not get a success.
   - Tests: `test_audit_trail.py::test_acknowledge_fails_loudly_when_audit_fails` (U4) and
     `test_import_audit.py::test_import_fails_loudly_when_audit_fails` (U5).
   - Rejected alternative: writing in one transaction. That would need one connection shared across two module
     schemas, which the module boundary forbids.
   - Rejected alternative: writing the audit entry first. That would leave entries that claim actions which then
     failed.
   - An outbox is the real fix and is recorded as out of scope.
7. **Ordering and ids.** `id` is the database identity as a decimal string. `list_events` returns the most
   recently **recorded** first (by id, not by the caller-supplied `at`, which can be a back-dated day stamp).
   - `get_event` returns `None` for an id that is unknown, not decimal, or beyond bigint.
   - `list_events` raises `ValueError` unless `1 <= limit <= 1000`.
   - Tests: `test_service.py::test_list_order_filters_and_limit_bounds` and `test_get_event_bad_ids` (U1). U2
     re-runs the same suite on SQL.
8. **The test suite never touches a shared database through audit.** `conftest.py` forces `AUDIT_STORE=memory`,
   the same way it forces `EVENTS_TRANSPORT`. SQL tests build `SqlAuditStore(engine)` on a temporary database.

**Contract additions** (`modules/audit/contract.py`), all typed:

- `AuditEvent.recorded_at: AwareDatetime | None = None`. It is set by the store (database `now()`, or
  `datetime.now(UTC)` in memory) and kept beside the caller's `at`.
- `AuditEvent.target` gets `min_length=1`.
- `class AuditRejected(ValueError)`.
- `CONFIRMATION_ACTIONS`, `BF18_VERBS`, `FORBIDDEN_DETAIL_KEYS`, `MAX_LIMIT = 1000`.
- `requires_validation(action: str) -> bool`.
- `check_event(event: AuditEvent) -> None`: rules 3 and 4, and raises `AuditRejected`.
- `render_line(event: AuditEvent, lang: Literal["fr", "ar"] = "fr") -> str`.
- `class AuditEntry(AuditEvent)` with `line: str`: the API response shape.
- `health()` delegates to `service.health()`. `PLANNED` is removed (only the stub test reads it).

**Store selection.**

- New setting `Settings.audit_store: Literal["db", "memory"] = Field("db", validation_alias="AUDIT_STORE")`.
- `service.store()` returns `SqlAuditStore()` for `db`. For `memory` it returns the process-wide
  `MemoryAuditStore` singleton, protected by a lock.
- The service functions take an injectable `store=` argument, like `repo=` in proc_contracts.
- Production default is `db`. `memory` exists for the suite, and for a developer who runs the API without
  PostgreSQL.

**Health.**

- `ok` with `details={"store": "db"|"memory"}`, plus `"events": <count>` for memory, when `store.ping()`
  succeeds.
- `down` with `details={"store": ..., "error": type(e).__name__}` when it fails.
- `db_schema="audit"` in both cases.

**Table `audit.events`** (migration `audit_0002_events`, `down_revision="audit_0001"`):

| column | type | null |
| --- | --- | --- |
| `id` | `BigInteger`, primary key, `Identity(always=True)` | no |
| `recorded_at` | `DateTime(timezone=True)`, `server_default=sa.text("now()")` | no |
| `at` | `DateTime(timezone=True)` | no |
| `actor` | `Text` | no |
| `actor_kind` | `Text`, CHECK in the four `ActorKind` values | no |
| `module`, `action`, `target` | `Text` | no |
| `sources` | JSONB | no |
| `calculation` | JSONB | yes |
| `validation` | JSONB | yes |
| `details` | JSONB | no |

Indexes: `ix_audit_events_target_id` on `(target, id)` and `ix_audit_events_module_id` on `(module, id)`.

After the table, the migration runs `op.execute` with exactly:

```sql
CREATE FUNCTION audit.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'audit.events is append-only: % refused', TG_OP USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER events_no_update_delete BEFORE UPDATE OR DELETE ON audit.events
  FOR EACH STATEMENT EXECUTE FUNCTION audit.refuse_change();
CREATE TRIGGER events_no_truncate BEFORE TRUNCATE ON audit.events
  FOR EACH STATEMENT EXECUTE FUNCTION audit.refuse_change();
```

The downgrade drops the table (which drops its triggers; DROP is not refused), then
`DROP FUNCTION audit.refuse_change()`.

Stated limit: a role that owns the table can still `ALTER TABLE ... DISABLE TRIGGER` or drop it. Closing that
needs a separate owner role, which `docs/plans/2026-11-27-issue-3-*.md` keeps out of scope.

**Rendering.** The separator is `" · "`. Every field is cleaned: each Unicode control character (category `Cc`)
becomes a space, and runs of spaces collapse to one. The time is `at` converted to UTC, as
`YYYY-MM-DD HH:MM UTC`. A source renders as `{kind} {ref}`, plus ` ({version})` when it has a version, and sources
are joined with `", "`.

| part | French (`fr`) | Arabic (`ar`) |
| --- | --- | --- |
| sources label | `sources : …` | `المصادر : …` |
| no source | `aucune` | `لا شيء` |
| calculation | `calcul : {name} {version}` | `الحساب : {name} {version}` |
| no calculation | `calcul : aucun` | `الحساب : لا يوجد` |
| confirmed | `validé par {by} le {YYYY-MM-DD HH:MM UTC}` | `صادق عليه {by} في {…}` |
| rejected | `refusé par {by} le {…}` | `رفضه {by} في {…}` |
| no validation | `sans validation humaine` | `دون مصادقة بشرية` |

The line is `{time} · {actor_kind}:{actor} · {action} · {target} · {sources} · {calculation} · {validation}`.
Identifiers and action names stay in English in both languages.

**The entries the existing actions write.** Every entry has `module` set to the writing module.

The calculation version is `CODE_VERSION = f"afi-platform {importlib.metadata.version('afi-platform')}"`, falling
back to `"afi-platform unknown"` when the package metadata is missing. It is defined once per caller module, in
its audit helper file.

| action (`action`) | actor / actor_kind | target | sources | calculation | validation | details (exact keys) |
| --- | --- | --- | --- | --- | --- | --- |
| `proc_contracts.alert_acknowledged` | `by.strip()` / `user` | `alert:{id}` | `record alert:{id}`, `record lot:{lot_id}`, `rule {rule_id}` | none | none: acknowledging is not a BF18 decision, nothing is sent | `alert_key`, `milestone`, `level`, `status_before`, `status_after`, `has_note` |
| `proc_contracts.alert_raised` / `_level_changed` / `_seen_again` / `_resolved` (one per saved change) | `system` / `system` | `alert:{id}` | `record lot:{lot_id}`, `rule {rule_id}`, plus `article {legal_reference.article}` with `version=legal_reference.version` when the alert has a legal reference | `proc_contracts.lot_alerts`, `CODE_VERSION`, inputs `{as_of, milestone, due}`, output `{level, days_left}` (resolved: `{status: "resolved"}`) | none | `alert_key`, `milestone`, `level`, `previous_level` (level change only), `status` |
| `proc_contracts.alerts_synced` (one per run, after the per-alert entries) | `system` / `system` | `alerts:{as_of}` | `rule alert_policy` | `proc_contracts.sync_alerts`, `CODE_VERSION`, inputs `{as_of}`, output = the report's counts | none | the `AlertSyncReport` counts (`active`, `raised`, `level_changed`, `seen_again`, `resolved`, `unchanged`, `published`) |
| `proc_contracts.step_recorded` | `recorded_by` / `user` | `lot:{lot_id}` | `record lot:{lot_id}` | `proc_contracts.derive_status`, `CODE_VERSION`, inputs `{step, on, previous}`, output `{status_before, status_after}` | `Validation(by=recorded_by, at=recorded_at as UTC, decision="confirmed")` | `event_id`, `step`, `on`, `previous`, `correction`, `flags`, `has_note` |
| `proc_importers.import_run` | `system` / `system` | `import:{as_of}` | `document tenders_2026.json`, `document plan_2026.json` | none | none | `regenerated_from_raw`, `tender_lots`, `plan_items`, `reapplied_steps`, `conflicts` (count), `orphan_events` (count) |

Per-alert sync entries use `at = _day_stamp(as_of)`; the others use `datetime.now(UTC)`. Free-text `note`, the
alert `message` and any lot label are never copied.

Not chosen: subscribing audit to the event bus. Acknowledge, resolution and import publish no event
(`service.py:216,400-405`), the events carry no actor, and handler failures are swallowed (`kernel/events.py`), so
the trail would have silent holes.

## Work units

Every unit runs from `platform/`. No unit installs packages or starts services: the dispatching session provides
the environment (PostgreSQL reachable at `DATABASE_URL` for integration tests).

### U1: audit contract, service, memory store, setting

- **Module:** `platform/modules/audit` (plus one setting in `kernel/config.py` and one line in `conftest.py`)
- **Depends on:** none
- **Files:** `modules/audit/contract.py`, `modules/audit/service.py`, `modules/audit/adapters/__init__.py` (new,
  empty), `modules/audit/adapters/memory.py` (new), `kernel/config.py`, `conftest.py`,
  `modules/audit/tests/test_contract.py`, `modules/audit/tests/test_service.py` (new),
  `modules/audit/tests/test_render.py` (new).
  - This is more than five files, but every one is small and in, or next to, a module that has no code today.
  - The unit's reading set is these files plus `kernel/health.py` and `modules/proc_contracts/service.py:28-33,446-454`
    as the pattern.
- **Change:**
  - **contract.py:** make every contract addition listed under Approach.
    - `check_event` implements rules 3 and 4.
    - `render_line` implements the Rendering section exactly.
    - `health()` becomes `from modules.audit import service; return service.health()`.
    - Remove `PLANNED` and the `stub_health` import.
    - Keep the lazy `service` imports in `record`, `get_event` and `list_events`.
  - **service.py:**
    - `class AuditStore(Protocol)` with:
      - `append(event: AuditEvent) -> AuditEvent` (returns a copy with `id` and `recorded_at` set);
      - `get(event_id: int) -> AuditEvent | None`;
      - `list(target: str | None, module: str | None, limit: int) -> list[AuditEvent]`;
      - `ping() -> dict`.
    - `store() -> AuditStore`, chosen from `get_settings().audit_store`. For `db`,
      `from modules.audit.adapters.sql import SqlAuditStore; return SqlAuditStore()` is imported lazily, because
      that file arrives in U2.
    - `record(event, store=None)`: `check_event(event)`, then `store.append(event)`.
    - `get_event(event_id, store=None)`: parse `event_id`. Return `None` unless it matches `^[1-9][0-9]{0,18}$`
      and is at most `2**63 - 1`.
    - `list_events(target, *, module, limit, store=None)`: `ValueError` unless `1 <= limit <= MAX_LIMIT`.
    - `health()` as described under Approach.
    - `_reset_memory_store()` for audit's own tests only.
  - **adapters/memory.py:** `MemoryAuditStore`.
    - Events are kept as `model_dump(mode="json")` dicts in a list under a `threading.Lock`.
    - Ids count up from 1.
    - `append`, `get` and `list` re-validate on the way out, so the memory store returns exactly what the SQL
      store would, with dates as JSON values in `details`.
  - **kernel/config.py:** add `audit_store` to `Settings`, next to `events_transport`.
  - **conftest.py:** add `os.environ["AUDIT_STORE"] = "memory"`, with a one-line comment, next to
    `EVENTS_TRANSPORT`.
- **Tests:**
  - **test_contract.py:** delete the two stub tests (`:18`, `:31`) and keep the four model tests. Add:
    - `test_target_must_not_be_empty`.
    - `test_requires_validation_boundaries`:
      - `proc_contracts.step_recorded` → true; `human.confirmed` → true; `x.approved` → true;
        `x.paid` → true;
      - `x.approval_prepared` → false; `proc_contracts.alert_acknowledged` → false; `x.confirmed_draft` → false;
        `approved` with no dot → true (the single segment is the last segment).
    - `test_check_event_refuses_bf18_without_validation_and_accepts_rejected_validation`. A validation with
      `decision="rejected"` satisfies the rule: the block is present.
    - `test_forbidden_detail_keys_nested_and_case_insensitive`: `{"Name": ...}` is refused;
      `{"x": {"phone": ...}}` is refused; `{"items": [{"cin": ...}]}` is refused; `{"lot_id": ...}` is accepted.
  - **test_render.py:**
    - golden French and Arabic lines for a full event (two sources, one with a version, a calculation, and a
      confirmed validation);
    - the variants with no source, no calculation, no validation, and a rejected validation;
    - `test_line_is_single_line_even_with_newlines_in_fields` (`\n`, `\r`, `\t` in actor and target);
    - a non-UTC `at` (`+01:00`) rendered in UTC.
  - **test_service.py:** use a fresh `MemoryAuditStore()` passed as `store=`.
    - `record` returns ids `"1"` then `"2"` with `recorded_at` set;
    - `test_bf18_action_without_validation_is_refused_and_not_stored` (the store is empty afterwards);
    - `test_list_order_filters_and_limit_bounds`: most recent first; filter by target, by module, and by both;
      `limit` 0 and 1001 raise, 1 and 1000 pass; at most `limit` items come back;
    - `test_get_event_bad_ids`: `"abc"`, `"0"`, `"-1"`, `""`, `"9223372036854775808"` give `None`;
      `"9223372036854775807"` gives `None` without raising;
    - `test_returned_event_is_a_copy`;
    - `test_health_ok_in_memory` (status `ok`, `db_schema` `audit`, details `store` `memory`);
    - `test_health_down_reports_error_type_only` (a store whose `ping` raises with a message containing a URL:
      the details hold only the exception type name);
    - `test_contract_functions_use_configured_store` (through `modules.audit.contract`, with `AUDIT_STORE=memory`
      from conftest, after `_reset_memory_store()`).
- **Done when:** `pytest modules/audit app/tests/test_api.py kernel -rs` and `lint-imports` are green.

### U2: SQL store, migration `audit_0002`, append-only triggers, docs

- **Module:** `platform/modules/audit`
- **Depends on:** U1 (models, `AuditStore` protocol, `check_event`)
- **Files:** `modules/audit/adapters/sql.py` (new), `modules/audit/migrations/audit_0002_events.py` (new),
  `modules/audit/tests/test_store_sql.py` (new), `kernel/tests/test_migrations_all.py`, `README.md`,
  `.env.example`.
- **Change:**
  - **adapters/sql.py:** `SqlAuditStore(engine=None)`, defaulting to `kernel.db.get_engine()`, with a Core
    `Table("events", MetaData(schema=SCHEMA), ...)` matching the migration.
    - `append` does `insert(...).returning(id, recorded_at)` in `engine.begin()` and returns a copy with
      `id=str(id)` and `recorded_at` set.
    - `get` and `list` are `SELECT`s ordered by `id DESC`.
    - `ping` runs `SELECT 1 FROM audit.events LIMIT 1` and returns `{}`.
    - JSON columns hold `model_dump(mode="json")` of `sources`, `calculation`, `validation` and `details`.
    - The class issues no UPDATE or DELETE.
    - Turn `psycopg.errors.UndefinedTable` into a clear `RuntimeError` ("run python -m kernel.migrations
      upgrade"), as `proc_contracts/adapters/sql.py` `_migrated()` does.
  - **audit_0002_events.py:** the table, indexes, CHECK, function and triggers exactly as under Approach. It holds
    a frozen copy of the column definitions; it does not import the adapter. The downgrade order is given under
    Approach.
  - **test_migrations_all.py:** add `"audit": {"alembic_version", "events"}` to `EXPECTED_RELATIONS`.
  - **README.md:**
    - The "État des modules" table moves `audit` out of the stubs (`:219`) and describes it: the append-only
      table, its routes and the CLI.
    - "Ajouter un module" (`:209`) names another stub (`modules/identity/`) as the example.
    - The environment variable table (`:222`) gains `AUDIT_STORE` (`db` by default, `memory` for tests).
    - The API section (`:147`) lists `GET /audit/events` and `GET /audit/events/{id}`.
    - In French.
  - **.env.example:** add `AUDIT_STORE=db`, with a comment.
- **Tests** (`test_store_sql.py`): `pytestmark` integration plus a skip without the DB, and a module fixture
  `temporary_database()` → `guarded_engine` → `migrations.upgrade(engine=eng)` → `SqlAuditStore(eng)`.
  - The same behaviour cases as U1's `test_service.py`, run against the SQL store: ids, order, filters, limit,
    bad ids, BF18 refusal (nothing inserted), the JSON round trip of `details` with a date value, and aware
    `recorded_at`.
  - `test_update_delete_truncate_are_refused`: insert one event, then run each statement through `text()` in its
    own transaction:
    - `UPDATE audit.events SET actor = 'x'`;
    - `DELETE FROM audit.events`;
    - `TRUNCATE audit.events`;
    - `UPDATE audit.events SET actor = 'x' WHERE id = -1` (no matching row; still refused).

    Each raises `sqlalchemy.exc.DBAPIError` whose `orig.sqlstate == "42501"`, and the stored row reads back
    unchanged afterwards.
  - `test_downgrade_then_upgrade_round_trip`: `migrations.downgrade` then `upgrade` on a temporary database; the
    table and the function are recreated, and the refusal still holds.
  - `test_ping_on_unmigrated_database_raises_clear_error`: an upgrade limited to the kernel owner, or a fresh
    temporary database without the audit migrations.
- **Done when:** `pytest modules/audit kernel/tests/test_migrations_all.py app/tests/test_schema_isolation.py -rs`
  is green with PostgreSQL reachable, with no skip; and `lint-imports` is green.

### U3: read-only API route and CLI command

- **Module:** `platform/modules/audit/adapters` and `platform/app`
- **Depends on:** U1 (`list_events`, `get_event`, `render_line`, `AuditEntry`)
- **Files:** `modules/audit/adapters/http.py` (new), `app/api.py`, `app/cli.py`, `app/tests/test_api_audit.py`
  (new), `app/tests/test_cli_audit.py` (new).
- **Change:**
  - **adapters/http.py:** `router = APIRouter(tags=["audit"])`.
    - `GET /audit/events` takes query `target: str | None`, `module: str | None`,
      `limit: int = Query(100, ge=1, le=1000)` and `lang: Literal["fr","ar"] = "fr"`. It returns
      `list[AuditEntry]`, each entry being the event plus `line=render_line(event, lang)`.
    - `GET /audit/events/{event_id}` takes `lang` and returns `AuditEntry`, or `HTTPException(404, ...)`.
    - It calls `modules.audit.contract` only. There is no POST, PUT, PATCH or DELETE.
  - **app/api.py:** import the router and `app.include_router(audit_router)` next to the others (`:11-13,31-33`).
  - **app/cli.py:** a new subcommand, `rassed audit [--target T] [--module M] [--limit N] [--lang fr|ar]`.
    - It prints `#{id} {line}` per entry, most recent first, or `Aucune entrée d'audit.` when there is none.
    - A `ValueError` from the limit prints `Refusé : …` to stderr and returns 2.
    - It is registered after `record-step` and follows the `_stored_alerts` pattern (`app/cli.py:46-60`).
- **Tests:** these use `TestClient(app)`. The suite's memory store is reset in the fixture through
  `modules.audit.service._reset_memory_store()`; `app` may import a module service, as `test_api_stored_alerts.py`
  already does. Entries are seeded through `modules.audit.contract.record`.
  - `test_list_returns_entries_with_one_line_each`: a newest-first order; each `line` has no newline.
  - `test_list_filters_by_target_and_module`.
  - `test_limit_bounds`: 0 and 1001 give 422; 1 gives one entry.
  - `test_get_one_and_404`: also `/audit/events/abc` gives 404, not 500.
  - `test_lang_ar_returns_arabic_labels`.
  - `test_audit_routes_are_read_only`: POST, PUT, PATCH and DELETE on both paths give 405.
  - `test_health_audit_is_ok`: `/health/audit` gives `ok`, and `/health` is still `ok`.
  - `test_cli_audit_lists_lines_and_empty_message` (capsys, `main(["audit", ...])`).
  - `test_cli_audit_refuses_bad_limit` (exit code 2).
- **Done when:** `pytest app modules/audit -rs` and `lint-imports` are green.

### U4: proc_contracts writes its audit entries

- **Module:** `platform/modules/proc_contracts`
- **Depends on:** U1 (`modules.audit.contract.record`, the models, and the memory store under tests)
- **Files:** `modules/proc_contracts/audit_trail.py` (new), `modules/proc_contracts/service.py`,
  `modules/proc_contracts/tests/test_audit_trail.py` (new).
- **Change:**
  - **audit_trail.py:** it imports `from modules.audit import contract as audit` and nothing else from audit.
    - It defines `CODE_VERSION` and a module logger.
    - It builds the event for each proc_contracts row of the entries table under Approach, exactly as specified:
      `acknowledged(stored_before, stored_after, by, has_note)`, `sync_change(saved_alert, change, as_of,
      previous_level)`, `synced(report)`, `step_recorded(saved: RecordedEvent)`.
    - It defines `write(event)`, which calls `audit.record(event)`. On any exception, `write` logs
      `logger.exception("audit write failed: %s %s", event.action, event.target)` and re-raises.
    - Times are made aware UTC when naive (`recorded_at` read back from a store may be naive).
  - **service.py:**
    - **`acknowledge_alert`:** after `repo.save_alerts(...)[0]` (`:442`), write the entry, then return the saved
      alert.
    - **`sync_alerts`:** keep a local `change_of: dict[str, tuple[str, str | None]]` for each key, holding the
      change type (`raised`, `level_changed`, `seen_again` or `resolved`) and the previous level. Fill it in the
      same branches that fill `counts`. The `publish` dict and its behaviour stay unchanged.
      - After the publish loop (`:400-405`), write one per-alert entry for every saved alert whose key is in
        `change_of`, in the order `saved` returns them.
      - Build the `AlertSyncReport`, write the `alerts_synced` entry, then return the report.
      - A sync that raises `ValueError` (`:350-353`) writes nothing.
    - **`record_event`:** after `bus.publish` (`:216`), write the `step_recorded` entry with its `Validation`.
- **Tests** (`test_audit_trail.py`): these use the existing `InMemoryRepository` (`adapters/memory.py`) and the
  helpers in `tests/helpers.py`. Entries are read only through `modules.audit.contract.list_events(target=...,
  module="proc_contracts")`, newest first; the suite store is shared, so assert on the newest entries and on
  counts before and after.
  - `test_acknowledge_writes_one_entry_without_the_note`: the actor and target are as specified;
    `details["has_note"] is True`; the note text appears nowhere in `model_dump_json()` of the entry;
    `render_line` contains `alert:{id}`.
  - `test_refused_acknowledge_writes_nothing`: blank `by`, unknown, already acknowledged and resolved alerts each
    add no entry.
  - `test_sync_writes_one_entry_per_change_and_one_summary`: the first sync on a lot with two active milestones
    gives two `alert_raised` entries and one `alerts_synced` entry. The summary's calculation output equals the
    report's counts.
  - `test_resync_same_day_writes_only_the_summary`.
  - `test_level_change_and_resolution_entries`: carry `previous_level` and `status: resolved`, and an `article`
    source with a version when the alert has a legal reference.
  - `test_backwards_sync_writes_nothing`.
  - `test_record_event_entry_carries_confirmed_validation`: `validation.by == recorded_by`, `decision ==
    "confirmed"`, `calculation.name == "proc_contracts.derive_status"`, and the note is not copied.
  - `test_refused_step_writes_nothing`: `confirmed=False`.
  - `test_acknowledge_fails_loudly_when_audit_fails`: monkeypatch `modules.audit.contract.record` to raise. The
    call raises; the alert is nevertheless stored as acknowledged in the repo (state committed); and a log record
    names the action and the target.
  - `test_no_personal_or_free_text_keys_in_any_entry`: every entry written by the tests above passes
    `audit.check_event` and has only the keys listed in the table.
- **Done when:** `pytest modules/proc_contracts app/tests -rs` and `lint-imports` are green. The existing alert and
  step tests pass unchanged.

### U5: proc_importers writes its audit entry

- **Module:** `platform/modules/proc_importers`
- **Depends on:** U1
- **Files:** `modules/proc_importers/service.py`, `modules/proc_importers/tests/test_import_audit.py` (new).
- **Change:** in `run_import` (`service.py:25-32`), after `contracts.replace_all` returns and the `ImportReport` is
  built, record the `proc_importers.import_run` entry exactly as in the Approach table, then return the report.
  - It imports `from modules.audit import contract as audit` only.
  - The same log-then-re-raise behaviour as U4's `write`, implemented locally: one small function, because
    proc_importers cannot import proc_contracts' `audit_trail.py`.
  - `CODE_VERSION` is not needed (no calculation).
- **Tests:** monkeypatch `modules.proc_contracts.contract.replace_all` to return a `ReplaceReport` with two
  conflicts and one orphan event, so no database is needed; conftest's synthetic clean files are read for real.
  - `test_import_writes_one_entry_with_counts_only`: `details["conflicts"] == 2`, `details["orphan_events"] == 1`,
    the sources are the two clean file names, and there is no lot id or date list in the entry.
  - `test_failed_import_writes_nothing`: `replace_all` raises.
  - `test_import_fails_loudly_when_audit_fails`.
- **Done when:** `pytest modules/proc_importers -rs` and `lint-imports` are green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | The contract, service and setting that every other unit calls |
| 2 | U2, U3, U4, U5 | Each needs only U1. Their files are disjoint: U2 has the audit SQL adapter, migration, `kernel/tests/test_migrations_all.py`, README and `.env.example`; U3 has `modules/audit/adapters/http.py`, `app/api.py`, `app/cli.py` and two new `app/tests` files; U4 has proc_contracts; U5 has proc_importers |

U2 and U3 both create files under `modules/audit/adapters/`, but different ones. `adapters/__init__.py` belongs to
U1. U3 and U4 do not depend on U2, because the suite runs on the memory store; the SQL path is proved by U2's
integration tests.

## Test strategy

- The spec is the Approach rules 1 to 8 and the entries table. Each rule names its test above. Those tests assert
  observable behaviour, not the implementation:
  - the refused statement and its SQLSTATE;
  - nothing stored after a refusal;
  - the exact rendered line;
  - the absence of the note text in the serialized entry.
- The U1 behaviour cases are written once against the `AuditStore` protocol. U2 runs them against SQL, so the two
  adapters cannot drift. The implementer of U2 may factor the shared cases into a helper inside
  `modules/audit/tests/`.
- Commands, from `platform/`: `lint-imports`, then `pytest -rs`. CI runs the same with PostgreSQL and
  `AFI_TESTS_FORBID_SKIPS=1`, so the U2 integration tests must run there, not skip.
- No test needs AFI's files. The importer test uses the conftest synthetic set.
- Not covered deterministically: concurrent appends from the API and the worker at the same instant. The identity
  column makes the ids unique; order is the commit order of the inserts. No ordering is promised between two
  processes.

## Edge cases

- **Empty store:** `list_events` gives `[]`, the CLI prints the empty message, and `get_event("1")` gives `None`.
- **Limit:** exactly 1 and exactly 1000 pass; 0 and 1001 are refused, in the service (`ValueError`) and in the API
  (422).
- **An id that is not a decimal or overflows bigint:** `None` and a 404, never a 500 or a database error.
- **A BF18 action with `decision="rejected"`:** stored. A refusal by a human is itself a validation.
- **An action named `x.approval_prepared`:** not BF18. The agent prepared it; nobody decided.
- **A same-day re-sync:** one summary entry and no per-alert entries.
- **A backwards sync:** no entry at all.
- **An acknowledge with a note made only of spaces:** `has_note` is false (the service already strips the note,
  `service.py:441`).
- **A naive datetime from a store** (`recorded_at`): treated as UTC before building `Validation.at`, which
  requires an aware datetime.
- **`details` holding a `date`:** stored and returned as an ISO string in both stores.
- **Newline or tab characters in a client-supplied `by`:** the rendered line stays one line. The stored `actor`
  keeps the original text.
- **The JSON read-only store** (`RASSED_TENDER_SOURCE=json`): acknowledge, sync and record raise `ReadOnlyStore`
  before any audit write, so no entry claims an action that did not happen.
- **An UPDATE matching no row:** still refused (statement-level trigger).

## Project rules

- **Numbers from code.** The audit records numbers that code already produced (report counts, levels, days left,
  statuses) and computes none itself. No model is called anywhere in this change.
- **Humans decide (BF18).** The trail makes confirmations checkable:
  - `step_recorded`, the one confirmed human decision on `main`, carries a `Validation` naming who confirmed it;
  - `record` refuses any BF18-named action that has none (rule 3).
  - Acknowledging an alert sends, approves and notifies nothing, so it is recorded as a user action without a
    validation block.
  - Nothing in this change awards, approves, signs, notifies or pays.
- **Data protection.** No model call, so nothing leaves AFI. `details` holds ids, codes, counts and dates only:
  - rule 4 refuses the usual personal and free-text keys;
  - the callers never copy notes, alert messages or lot labels;
  - the import entry holds counts, not lot lists.
  - The `actor` field holds whatever the client sends as `by` or `recorded_by` today. That is the identity the
    ruling keeps opaque until #7.
- **Citations.** An alert with a legal reference gets an `article` source with its version (`SourceRef` already
  refuses an article without a version, `contract.py:29-30`). The rule id is recorded as a `rule` source.
- **Languages.** The rendered line exists in French and Arabic (labels above). Code identifiers stay in English.
  README text is in French.
- **Module boundaries.** proc_contracts and proc_importers import `modules.audit.contract` only. `audit` imports no
  other module. `app` mounts the audit router as it does the others. `lint-imports` is a gate in every unit.
- **No secret in the repo.** `.env.example` gains `AUDIT_STORE=db`, which is not a secret.

## Interaction surface

- **`modules.audit.contract` consumers.** None today (repository-wide grep). After this change: proc_contracts
  (`audit_trail.py`), proc_importers (`service.py`), `modules/audit/adapters/http.py`, `app/cli.py`, and `app/api.py`
  (`/health/audit` through `module_health`, `app/api.py:36-37`).
- **The `AuditEvent` model change** (`recorded_at` added, `target` non-empty). The only existing constructor is
  `modules/audit/tests/test_contract.py`, which uses a non-empty target.
- **`PLANNED` removal.** The only reader is the stub test, which is deleted. `kernel/health.stub_health` stays,
  because other stubs use it.
- **proc_contracts actions.** The API routes `http.py:44-48,76-88`, the CLI `app/cli.py:62-70,88-97` and the
  worker `app/worker.py:66-72` keep their signatures and responses.
  - New failure mode: an audit store failure now surfaces as an error (500 on the API, an exception in the CLI and
    the worker) after the state change. This is rule 6, by design.
  - The bus events (`step_recorded`, `alert_raised`) are unchanged.
- **`/health`.** It gains a real `audit` status. In production it is `down`, so `/health` reports `degraded`,
  when the `audit.events` table is missing or the database is unreachable. Under tests it is `ok` (memory), which
  keeps `app/tests/test_api.py:26` green.
- **Schema.** New table `audit.events`, function `audit.refuse_change()` and two triggers.
  - `kernel/tests/test_migrations_all.py` gains the table in the inventory. Functions and triggers are not
    inventoried (`:70-73`).
  - `app/tests/test_schema_isolation.py` must stay green: the migration's SQL names only `audit.`.
  - `test_full_round_trip` and `test_upgrade_twice_is_a_no_op` in `test_migrations_all.py` exercise the downgrade
    and the idempotence.
- **Roles.** There is no auth on any route today (identity, #7, is open). The audit routes are as open as every
  other route. That is acceptable only because `details` holds no personal data (rule 4). Protecting the routes
  belongs to #7.
- **Events and jobs.** The daily job now writes audit entries. A failure in the audit store fails the Celery task
  after the alerts are saved; the next day's sync proceeds normally. No new bus event.
- **Screens.** None: `web/` has no screen yet. The API returns `line` in French or Arabic for the screen that
  comes later.

## Risks and open questions

- No `BLOCKING` question. The scope ruling settled identity, scope and data protection.
- Non-blocking: `CODE_VERSION` is the package version, never bumped so far (`0.1.0`), so it cannot tell two
  builds apart. Assumption: acceptable for phase 1. A build-time git SHA is a follow-up (ops).
- Non-blocking: the owner role can disable the triggers. Assumption: acceptable until per-module roles exist (kept
  out of scope by #3's plan). The README states it.
- Non-blocking: the two writes are not atomic (rule 6). Assumption: a loud failure is enough for phase 1. A
  transactional outbox is the follow-up if the trail must be gap-free.
- Non-blocking: the Arabic labels should be checked by an Arabic-speaking team member. The keys and structure do
  not change if the wording does.
- Open blocker issues: #2 and #3 are closed. #7 (identity) is open but, per the ruling, not a prerequisite. This
  plan assumes nothing from it: `actor` is an opaque string.

## Verification

1. Quality gates, from `platform/`: `lint-imports`, then `pytest -rs` with PostgreSQL reachable
   (`docker compose up -d --wait postgres redis`) and `AFI_TESTS_FORBID_SKIPS=1`. There must be no skip other than
   `afi_data`.
2. The real path, on the stack:
   1. `python -m kernel.migrations upgrade`.
   2. `rassed import-afi`.
   3. `celery -A app.worker call proc_contracts.daily_alerts`, or call `sync_alerts` from a shell.
   4. `rassed ack <id> --by <opaque-id> --note "..."`.
   5. `rassed record-step <lot> <step> <date> --by <opaque-id> --confirm`.
   6. `rassed audit --limit 20`. The import, the sync summary and per-alert entries, the acknowledgement and the
      confirmed step each show as one line; the step line says `validé par`.
   7. `curl /audit/events?lang=ar` returns the same entries with Arabic labels.
   8. In `psql`, `DELETE FROM audit.events;` fails with `audit.events is append-only: DELETE refused`.
3. A regression after merge would show as:
   - `/health` reporting `degraded` with `audit: down` (migration not applied);
   - an acknowledge or a step recorded with no matching line in `rassed audit`;
   - an entry whose `details` holds a note or a name.

## Out of scope

- Authenticated actors, role checks on the audit routes, and an `api_client` actor: #7.
- Audit entries for modules that are not built yet (proc_or decisions, proc_legal answers, guards egress, the
  inference calls): each writes its own entries in its own issue through `modules.audit.contract.record`.
- An audit screen in `web/`.
- Database role separation (an owner distinct from the app user), so that the triggers cannot be disabled by the
  app's own role.
- A transactional outbox for gap-free auditing across modules.
- Retention and archiving of audit entries, and export.
- Hash-chaining entries for tamper evidence.

## Design review

To be filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort `max`).
