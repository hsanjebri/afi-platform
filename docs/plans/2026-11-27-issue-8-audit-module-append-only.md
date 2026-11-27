# Audit module: append-only trail of who, what, sources, calculation and validation

- **Issue:** #8 (kata `65z1`)
- **Status:** Draft, revised after Codex rounds 1 and 2 (final; see Design review)
- **Kind / product:** foundations · platform
- **Modules touched:**
  - `platform/modules/audit`: built from the stub;
  - `platform/modules/proc_contracts`: writes entries and owns the repair pass;
  - `platform/modules/proc_importers`: writes entries;
  - `platform/app`: route and CLI;
  - `platform/kernel`: one setting, its test, and one inventory line;
  - `platform/conftest.py`, `README.md`, `.env.example`.
- **Plan item:** S1-07 · phase 1 · wave 1
- **Date:** 2026-11-27
- **Base:** `origin/main` at `141f033`. Branch `issue-8-audit-module-append-only`, worktree
  `AFI-wt/issue-8-audit-module-append-only`.
- **Scope rulings:** issue comment 7219601337 (before planning) and comment 7220013386 (after audit round 1).
  Both are summarized in Context.

## Context

Every rule in `CLAUDE.md` that protects AFI depends on a trail somebody can read after the fact: "facts from
code", "humans decide", and "cite the article and version". The trail must show who did what, on which record,
from which sources, with which calculation and which code or rule version, and which person confirmed it. The
`audit` module was declared for this purpose by #2, but only its contract exists. Its service raises
`NotImplementedError`, and its schema holds nothing but the Alembic version table.

The first ruling (comment 7219601337) fixes the boundaries:

- Identity (#7, still open) is not a prerequisite. `actor` stays an opaque id string with `actor_kind`.
- #8 delivers an append-only table in schema `audit` (migration `audit_0002`), on which UPDATE, DELETE and
  TRUNCATE are refused by the database. It also delivers the three contract functions, a read-only API route,
  and real health.
- Each entry renders as one readable line.
- A human-confirmed (BF18) action recorded without a `validation` block is refused.
- "Demo scenarios" are the actions that exist on `main` today.
- Personal data is never copied into `details`.

The second ruling (comment 7220013386, after the red team) answers a question this plan had left open: an
action commits before its audit entry is written, so what happens if the audit write fails? Audit writes become
**idempotent and repairable from committed state**, not atomic:

- `record` takes a deterministic `dedupe_key`. The key is unique in the store, and a second `record` with the
  same key returns the existing entry.
- Writers derive both the key and the entry from data they have already committed.
- proc_contracts runs a repair pass from `sync_alerts`, and therefore from the daily worker. The pass re-emits any
  missing entries for its committed history, so a gap left by a failed audit write closes on the next run.

The outcome: every state-changing action that exists today leaves exactly one entry. Those actions are the alert
history the daily sync commits, alert acknowledgement, a confirmed life-cycle step, and the AFI import. Entries
can be listed over the API or the CLI, one line each, and nobody can rewrite them through SQL.

## Current state

All paths are relative to `platform/` in the worktree (`origin/main` at `141f033`).

**The audit module (stub):**

- `modules/audit/contract.py:13-14`: `SCHEMA = 'audit'`, `PLANNED = ['record', 'get_event', 'list_events']`.
- `modules/audit/contract.py:16-17`: `ActorKind` is user, agent, api_client or system. `SourceKind` is article,
  rule, document, record, web or model.
- `modules/audit/contract.py:20-31`: `SourceRef(kind, ref, version)`. An article must carry a version, and a
  version must not be blank.
- `modules/audit/contract.py:34-45`: `Calculation(name, version, inputs, output)` and
  `Validation(by, at: AwareDatetime, decision: confirmed|rejected, comment)`.
- `modules/audit/contract.py:48-63`: `AuditEvent(id, at, actor, actor_kind, module, action, target: str, sources,
  calculation, validation, details)`.
  - `target` has no `min_length` (:55).
  - `human_confirmed` (:61-63) is derived from `validation`, so it cannot express "this action needed a
    validation". The BF18 rule must hinge on the action instead.
- `modules/audit/contract.py:66-82`: `record`, `get_event` and `list_events(target=None, *, module=None,
  limit=100)` lazily import the service. `:85-86`: `health()` returns `stub_health(...)`.
- `modules/audit/service.py:1-17`: every function raises `NotImplementedError`.
- `modules/audit/migrations/audit_0001_schema.py`: the root revision only creates the schema. Its docstring says
  tables come "as `audit_0002` and later".
- `modules/audit/tests/test_contract.py:18,31`: two tests assert the stub. The model tests at `:36-71` stay valid.

**Platform conventions to follow:**

- `kernel/health.py:6`: `HealthStatus` is ok, degraded, down or stub. There is no `up`, so the ruling's "`up`"
  is `ok`.
- `modules/proc_contracts/service.py:446-454`: real health tries the store. It returns `ok`, or `down` with
  `details={"error": type(e).__name__}` only.
- `modules/proc_contracts/service.py:28-33`: `repository()` picks the adapter from settings, and the service
  functions take an injectable `repo`.
- `modules/proc_contracts/adapters/sql.py`: SQLAlchemy Core `Table`s on `MetaData(schema=SCHEMA)`.
  `SqlRepository(engine=None)` falls back to `kernel.db.get_engine()` (`kernel/db.py:9-13`).
- `modules/proc_contracts/migrations/proc_contracts_0002_alerts.py`: the pattern for a table migration.
  `op.create_table(..., schema=SCHEMA)`, a JSON/JSONB variant, `DateTime(timezone=True)`, named indexes, and a
  downgrade in reverse order.
- There is no trigger, RULE, function, GRANT or REVOKE in any migration today.
- `kernel/tests/test_migrations_all.py:33-38`: `EXPECTED_RELATIONS` per schema; `audit` is
  `{"alembic_version"}`. `:70-73` inventories only relkinds `r, p, v, m, f`, so functions, triggers and sequences
  are not listed, but a new table must be.
- `app/tests/test_schema_isolation.py:27`: an SQL-looking literal in module code must not name another module's
  schema.
- `kernel/config.py:65-76`: `Settings` has flat fields with `validation_alias` (`events_transport` at :72), and
  `get_settings()` is `@lru_cache`d (:116-117).
- `kernel/tests/test_config.py:49-51` asserts the **exact** set of `Settings` fields, so adding a field must
  update this test.
- `conftest.py:20-24`: the suite forces `AS_OF`, `RASSED_TENDER_SOURCE=json` and `EVENTS_TRANSPORT=memory`.
- `modules/proc_contracts/tests/test_stored_alerts_sql.py:17-30`: the database test pattern. It uses
  `pytestmark` (integration, skip without a database) and builds its engine with `temporary_database()`, then
  `guarded_engine(url)`, then `migrations.upgrade(engine=eng)`.
- CI runs PostgreSQL and Redis with `AFI_TESTS_FORBID_SKIPS=1`, so integration tests run there, and a skip fails
  the job.
- `pyproject.toml` `[tool.importlinter]`: modules are independent except
  `modules.** -> modules.*.contract`.
  - proc_contracts and proc_importers, **including their tests**, may import only `modules.audit.contract`.
  - The root `conftest.py` is outside the linted packages.

**The committed history these entries derive from:**

- `modules/proc_contracts/contract.py:237`: `AlertAction` is one of `raised`, `level_changed`, `seen_again`,
  `acknowledged` or `resolved`.
- `contract.py:270-276`: `AlertHistoryEntry(id, alert_id, at, action, by, note)`.
- `modules/proc_contracts/adapters/memory.py:47` assigns history ids. `adapters/sql.py:199-207` inserts rows and
  reads them back with their ids, ordered by id.
- `RecordedEvent.id` (`contract.py:167`) is assigned by `memory.py:22` and `sql.py:162` (`RETURNING`).
- Re-import deletes only `tender_lots` and `plan_items` (`sql.py:134-135`), so history and events survive it.
- `modules/proc_contracts/service.py:426-442` `acknowledge_alert`:
  - it refuses a blank `by` and an unknown, resolved or already acknowledged alert before any write;
  - it saves at :442;
  - **retrying after a success is refused** (:438-439).
  - Callers: `http.py:76-88`, actor `body.by`, and `app/cli.py:62-70`.
- `service.py:346-408` `sync_alerts`:
  - it refuses a backwards day (:350-353);
  - every history row it writes is stamped `_day_stamp(as_of)`, an aware UTC midnight (:327-329), with
    `by=None`;
  - it saves at :398 and publishes for raised, seen-again and level-changed alerts (:400-405).
  - A same-day rerun is a no-op for unchanged alerts, so **a retry cannot rebuild per-change information from
    transient state**.
  - Caller: worker `proc_contracts.daily_alerts` (`app/worker.py:66-72`), which calls `sync_alerts()`.
- `service.py:206-217` `record_event`:
  - `check_request` (:110-117) refuses `confirmed=False` and a blank `recorded_by`;
  - it saves at :215 and publishes at :216.
  - Callers: `http.py:44-48` and `app/cli.py:88-97`.
- Alert classification lives on the alert, not on the history row: `StoredAlert.kind`, `rule_status` and `flags`
  (`contract.py:259-264`).
  - The control-commission alert can carry `legal` and `to_confirm` with the `complete_file_not_validated` flag
    and no `legal_reference` (`service.py:293`).
- `modules/proc_importers/service.py:25-32` `run_import(from_raw)` calls `contracts.replace_all` and returns an
  `ImportReport` (`proc_importers/contract.py:13-20`).
  - Neither the report nor the store keeps an import run id.

**What does not exist:**

- No audit table, adapter, store selector, memory store, dedupe key or renderer, and no BF18 enforcement.
- No append-only mechanism and no per-module database role anywhere.
- No audit route or CLI command, and no screen (`web/` is placeholders).
- No caller of `modules.audit.contract`.
- No transaction spanning two modules.
- No authenticated actor: `by` and `recorded_by` are client free text, and the worker and the import have no
  actor.
- **No persisted import run id.** An import leaves no row of its own.
- No version for code or for the rule catalogue other than the package version (`afi-platform 0.1.0`,
  `pyproject.toml:6-7`).

## Approach

Build the module along proc_contracts lines. The contract holds the models, the pure checks and the renderer. The
service picks a store (SQL, or memory for the suite) and enforces the rules. The table is append-only through
database triggers.

Writers never build an entry from transient state. Each committed history row maps to exactly one entry, through
one builder, under one deterministic key. The same code path writes entries right after a commit and closes gaps
later.

**Rules this change guarantees.** Each rule has a named test.

1. **Append-only in the database.** On `audit.events`, every UPDATE, DELETE or TRUNCATE statement fails with
   SQLSTATE `42501`, including one that matches no row, and stored rows are unchanged afterwards.
   Test: `modules/audit/tests/test_store_sql.py::test_update_delete_truncate_are_refused` (U4).
2. **No mutation path, no shared aliases.**
   - The store protocol has only `append`, `get`, `list`, `existing` and `ping`. The contract exposes only
     `record`, `get_event`, `list_events` and `existing_keys`.
   - The memory store keeps each event as its JSON string and parses a new object on every read, so no caller
     ever holds a reference into stored data.
   - Tests: `test_service.py::test_stored_history_survives_mutation_of_input_and_output` (U3) and
     `test_api_audit.py::test_audit_routes_are_read_only` (U5).
3. **Idempotent record.**
   - `AuditEvent.dedupe_key` is required (1 to 200 characters) and unique in the store.
   - `record` on a key already stored returns the stored entry unchanged and stores nothing, even when the new
     event's other fields differ.
   - Two concurrent records of one key store one row: `ON CONFLICT DO NOTHING`, then a select.
   - Tests: `test_service.py::test_same_key_returns_existing_entry` (U3), and the same case on SQL in U4.
4. **BF18 refusal.** `record` raises `AuditRejected`, and stores nothing, when `requires_validation(action)` is true
   and `validation is None`. The check runs before the key lookup.
   - `requires_validation(action)` is true when the action is in `CONFIRMATION_ACTIONS` (exactly
     `{"proc_contracts.step_recorded", "human.confirmed"}`), or when its last dot-separated segment is one of
     `awarded`, `approved`, `signed`, `notified`, `paid` or `confirmed`.
   - Tests: `test_contract.py::test_requires_validation_boundaries` (U1) and
     `test_service.py::test_bf18_action_without_validation_is_refused_and_not_stored` (U3).
5. **No personal data in `details`.** `record` raises `AuditRejected` when any key of `details`, at any depth
   (inside dicts and lists) and compared case-insensitively, is one of:
   `{"name", "full_name", "first_name", "last_name", "phone", "telephone", "email", "cin", "rne", "address",
   "awardee", "bidder", "bidders", "note", "comment", "message"}`.
   - A human free-text note is never copied. Writers record `has_note: bool` instead.
   - Tests: `test_contract.py::test_forbidden_detail_keys_nested_and_case_insensitive` (U1), and one test per
     writer that checks a note is not copied (U6b, U7).
6. **One line per entry.** `render_line(event, lang)` returns text with no character of Unicode category `Cc`,
   `Zl` or `Zp`. That covers `\n`, `\r`, `\t`, U+0085, U+2028 and U+2029.
   - Tests: `test_render.py::test_line_is_single_line_whatever_the_fields_hold` (U1) and the golden lines in French
     and Arabic.
7. **Every committed action eventually has exactly one entry.**
   - Each wired action writes its entries immediately after its own commit.
   - If that write fails, the caller gets `AuditWriteFailed` (rule 10). The state stays committed.
   - Gaps in proc_contracts history close on the next `sync_alerts` run, which ends with the repair pass. That
     includes the daily worker, which calls `sync_alerts`.
   - A failed import's entry is written when the import is rerun: same committed result, same key.
   - The dedupe key guarantees that neither path duplicates.
   - Tests: `test_audit_repair.py::test_failed_acknowledge_audit_is_closed_by_next_sync_without_duplicate`,
     `::test_sync_failing_midway_is_completed_by_rerun_without_duplicate` and
     `::test_failed_step_audit_is_closed_by_next_sync` (U6b), and
     `test_import_audit.py::test_failed_import_audit_is_closed_by_rerun_without_duplicate` (U7).
8. **Ordering, ids and bounds.**
   - `id` is the database identity as a decimal string.
   - `list_events` returns the most recently recorded first: by id, not by the caller's `at`, which a repaired
     entry back-dates.
   - `get_event` gives `None` for an id that is unknown, not decimal, or beyond bigint.
   - `list_events` raises `ValueError` unless `1 <= limit <= 1000`.
   - Tests: `test_service.py::test_list_order_filters_and_limit_bounds` and `::test_get_event_bad_ids` (U3), and on
     SQL in U4.
9. **The suite never writes audit entries to a shared database, and every test starts from an empty store.**
   - `conftest.py` forces `AUDIT_STORE=memory`.
   - An autouse fixture there resets the memory store before each test. Every new `InMemoryRepository` numbers
     its history from 1, so without the reset a stale key from an earlier test would mask a missing entry.
   - Test: `test_audit_trail.py::test_entries_do_not_leak_between_tests` (U6b). It runs two tests that each
     create history id 1, and both see their own entry.
10. **An audit-write failure leaks nothing.**
    - The failure is logged as one `logger.warning` line holding only the action, the target, the `dedupe_key`
      and `type(exc).__name__`.
    - Nothing else is logged: never the exception message, `str(exc)`, `repr(exc)`, a traceback (`exc_info`) or a
      chained exception, and never through `logger.exception`.
    - The exception that reaches the caller is `AuditWriteFailed`, whose message holds those same four values. It
      is raised `from None`, so `__cause__` is `None` and `__suppress_context__` is true, and a server traceback
      cannot print the original exception either. SQLAlchemy errors carry statement parameters (actor and details)
      in their message.
    - This applies in `modules.audit.service.record` (any store exception other than `AuditRejected`) and in each
      writer's own `write()` helper (U6b, U7).
    - Tests: `test_service.py::test_store_failure_logs_and_raises_without_the_message` (U3),
      `test_audit_repair.py::test_audit_failure_log_carries_no_exception_text` (U6b) and
      `test_import_audit.py::test_audit_failure_log_carries_no_exception_text` (U7). Each test raises a synthetic
      exception whose message holds a marker string, then asserts the marker appears neither in `caplog.text` nor
      in `str()` of the raised exception.

**Contract** (`modules/audit/contract.py`), all typed:

- `AuditEvent` gains:
  - `dedupe_key: str = Field(min_length=1, max_length=200)`, required;
  - `recorded_at: AwareDatetime | None = None`, set by the store;
  - `target` gets `min_length=1`.
- `class AuditRejected(ValueError)`.
- `class AuditWriteFailed(RuntimeError)`, with
  `__init__(self, action: str, target: str, dedupe_key: str, error_type: str)`. It keeps those four values as
  attributes, and its message is built from them only.
- `CONFIRMATION_ACTIONS`, `BF18_VERBS`, `FORBIDDEN_DETAIL_KEYS`, `MAX_LIMIT = 1000`.
- `requires_validation(action) -> bool`.
- `check_event(event) -> None`: rules 4 and 5.
- `render_line(event, lang: Literal["fr","ar"] = "fr") -> str`.
- `class AuditEntry(AuditEvent)` with `line: str`.
- `existing_keys(keys: list[str]) -> set[str]`: which of these keys are already stored. An empty list gives an
  empty set.
- `health()` delegates to the service. `PLANNED` is removed.

**Store and setting.**

- `Settings.audit_store: Literal["db","memory"] = Field("db", validation_alias="AUDIT_STORE")`.
- `service.store()` returns `SqlAuditStore()`, or the process-wide `MemoryAuditStore` singleton protected by a
  lock.
- Every service function takes an injectable `store=`.
- Health is `ok` with `details={"store": ...}` (plus `"events": n` in memory) when `ping()` succeeds. Otherwise it
  is `down` with `{"store": ..., "error": type(e).__name__}`. `db_schema="audit"` in both cases.

**Table `audit.events`** (migration `audit_0002_events`, `down_revision="audit_0001"`):

| column | type | null |
| --- | --- | --- |
| `id` | `BigInteger`, primary key, `Identity(always=True)` | no |
| `dedupe_key` | `Text`, unique constraint `uq_audit_events_dedupe_key` | no |
| `recorded_at` | `DateTime(timezone=True)`, `server_default=sa.text("now()")` | no |
| `at` | `DateTime(timezone=True)` | no |
| `actor`, `module`, `action`, `target` | `Text` | no |
| `actor_kind` | `Text`, CHECK in the four `ActorKind` values | no |
| `sources`, `details` | JSONB | no |
| `calculation`, `validation` | JSONB | yes |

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

`INSERT ... ON CONFLICT (dedupe_key) DO NOTHING` never updates, so the trigger does not fire on a duplicate. The
downgrade drops the table, which drops its triggers (DROP is not refused), then the function.

Stated limit: the role that owns the table can still `DISABLE TRIGGER` or drop it. Closing that needs a separate
owner role, which #3's plan keeps out of scope.

**Rendering.** The separator is `" · "`. In every field, each character of category `Cc`, `Zl` or `Zp` becomes a
space, and runs of spaces collapse to one. The time is `at` converted to UTC, as `YYYY-MM-DD HH:MM UTC`. A source
renders as `{kind} {ref}`, plus ` ({version})` when it has a version, and sources are joined with `", "`.

| part | French (`fr`) | Arabic (`ar`) |
| --- | --- | --- |
| sources label | `sources : …` | `المصادر : …` |
| no source | `aucune` | `لا شيء` |
| calculation | `calcul : {name} {version}` | `الحساب : {name} {version}` |
| no calculation | `calcul : aucun` | `الحساب : لا يوجد` |
| confirmed | `validé par {by} le {time}` | `صادق عليه {by} في {time}` |
| rejected | `refusé par {by} le {time}` | `رفضه {by} في {time}` |
| no validation | `sans validation humaine` | `دون مصادقة بشرية` |

The line is `{time} · {actor_kind}:{actor} · {action} · {target} · {sources} · {calculation} · {validation}`.
Identifiers and action names stay in English in both languages.

**Entries, keys and the repair pass.**

`CODE_VERSION = f"afi-platform {importlib.metadata.version('afi-platform')}"`, falling back to
`"afi-platform unknown"`.

*Alert history row → entry* (`proc_contracts/audit_trail.py`, `alert_history_event(alert, row, repaired)`):

- **Key:** `proc_contracts.alert_history:{row.id}`. History ids are unique and never reused, because history is
  append-only by convention and re-import does not touch it.
- **action:** `proc_contracts.alert_{row.action}`, one of `alert_raised`, `alert_level_changed`,
  `alert_seen_again`, `alert_resolved` or `alert_acknowledged`. None of them is a BF18 name.
- **actor / actor_kind:** `row.by` / `user` when `row.by` is set. Otherwise `system` / `system`.
- **at:** `row.at`, made UTC when naive.
- **target:** `alert:{alert.id}`.
- **sources:**
  - `record alert:{alert.id}`;
  - `record lot:{alert.lot_id}`;
  - `rule {alert.rule_id}`;
  - plus `article {legal_reference.article}`, with `version=legal_reference.version`, when the alert has a legal
    reference.
- **calculation:** none for an acknowledged row. For any other row:
  `Calculation(name="proc_contracts.sync_alerts", version=CODE_VERSION,
  inputs={"as_of": row.at.date().isoformat(), "alert_key": alert.alert_key}, output={"action": row.action})`.
- **details**, exactly these keys:

  | key | value |
  | --- | --- |
  | `history_id` | the row id |
  | `alert_key` | `alert.alert_key` |
  | `milestone` | `alert.milestone` |
  | `kind` | `alert.kind` |
  | `rule_status` | `alert.rule_status` |
  | `flags` | `alert.flags` |
  | `system_note` | the row note, only when `row.by is None`: text generated by code, never typed by a person |
  | `has_note` | only when `row.by` is set |
  | `repaired` | the flag described below |

- **What the details are, and when they were read:**
  - `system_note` carries level information such as "Niveau X → Y". It comes from the committed row, not from
    transient state.
  - `kind`, `rule_status` and `flags` are read from the stored alert **when the entry is written**.
  - `repaired` is false **only** when the entry is written in the same call that inserted that history row.
    - That call knows the row's id: the repository's new `save_alerts_with_history` returns the ids it inserted
      (U6a).
    - The classification is then exactly the one committed with the row.
  - `repaired` is true for every other row the pass writes, whatever its timestamp. Its classification is then the
    alert's current one, and the flag says so.
  - No timestamp heuristic is used.
  - Human free text (an acknowledgement note), the alert `message` and lot labels are never copied.

*Recorded step → entry* (`step_event(rec)`):

- **Key:** `proc_contracts.step_recorded:{rec.id}`.
- **action:** `proc_contracts.step_recorded`. This is a BF18 action.
- **actor / actor_kind:** `rec.recorded_by` / `user`.
- **at:** `rec.recorded_at`, as UTC.
- **target:** `lot:{rec.lot_id}`.
- **sources:** `record lot:{rec.lot_id}`.
- **calculation:** `Calculation(name="proc_contracts.derive_status", version=CODE_VERSION,
  inputs={step, on, previous}, output={status_before, status_after})`.
- **validation:** `Validation(by=rec.recorded_by, at=rec.recorded_at as UTC, decision="confirmed")`. Every stored
  step passed `check_request`, so it was confirmed.
- **details:** `event_id`, `step`, `on`, `previous`, `correction`, `flags`, `has_note`.
- The entry is derived entirely from the immutable row, so a repaired entry is identical to an immediate one.

*The pass* (`proc_contracts.service.repair_audit_trail(repo=None, *, alert_ids=None, event_ids=None,
fresh_history_ids=frozenset())`):

1. Collect the candidates. For alerts: each stored alert (or the ones in `alert_ids`), each of its rows in
   `repo.alert_history(id)`, in alert-id then row-id order. Then each recorded step in `repo.list_events()` (or
   the ones in `event_ids`), in id order.
2. Ask `audit.existing_keys(all candidate keys)`.
3. Build and `audit.record` only the missing entries, in candidate order, through one `write()` that logs and then
   re-raises.
4. Return `AuditRepairReport(checked, written)`.

The proc_contracts contract exposes `repair_audit_trail() -> AuditRepairReport`.

*Who calls the pass:*

- **`acknowledge_alert`:** it saves through `repo.save_alerts_with_history(...)`, then calls
  `repair_audit_trail(repo, alert_ids=[alert_id], event_ids=[], fresh_history_ids={the id of the acknowledged row it
  just inserted})`.
- **`record_event`:** after its save and publish, `repair_audit_trail(repo, alert_ids=[], event_ids=[saved.id])`.
- **`sync_alerts`:** it saves through `repo.save_alerts_with_history(changes)` and keeps the returned alerts as
  `saved`, so publishing is unchanged. After the publish loop it runs the full pass with
  `fresh_history_ids = {the ids of every history row this call inserted}`, then returns the report.
  - The worker's `daily_alerts` calls `sync_alerts()` (`app/worker.py:72`), so the daily job runs the pass with no
    change to `worker.py`.
- A sync that raises `ValueError` (backwards day) runs no pass and writes nothing.
- On a database that predates this change, the first sync back-fills entries for all existing history and steps,
  with `repaired: true` on alert entries. That is the intended effect.
- A sync that commits no history row (nothing changed) writes no entry: the sync is audited through the history
  it commits. No per-run summary is written, because a summary would be built from the transient report, which
  the ruling excludes.

*Import → entry* (`proc_importers/service.py`):

- **Run id:** computed from **what was committed**, not from the importer's inputs.
  - `replace_all` merges recorded step dates into the lots before writing them (`proc_contracts/service.py:36-46`).
    Two same-day imports of the same files can therefore commit different lots.
  - So, after `replace_all` returns, the importer reads the committed state back through the proc_contracts
    contract: `contracts.list_tenders()` and `contracts.list_plan()`.
  - The run id is the `sha256` of the canonical JSON of `{as_of, from_raw, replace_report, committed_lots,
    committed_plan}`:
    - `json.dumps(..., sort_keys=True, separators=(",", ":"))`;
    - each model as `model_dump(mode="json")`;
    - lots sorted by `id`, plan items in their stored order;
    - truncated to 32 hex characters.
  - No run id is persisted anywhere, so this digest is the run id.
  - Limit: `list_tenders` and `list_plan` read the configured store. Under `RASSED_TENDER_SOURCE=json` (a developer
    setup) they read the JSON files while `replace_all` writes PostgreSQL, so the digest then covers the files. In
    production the store is `db`, and the read-back is exactly the committed rows.
- **Key:** `proc_importers.import_run:{run_id}`.
- **action:** `proc_importers.import_run`.
- **actor / actor_kind:** `system` / `system`.
- **target:** `import:{as_of}:{run_id[:12]}`.
- **sources:** `document tenders_2026.json` and `document plan_2026.json`.
- **calculation:** none.
- **details:** `run_id`, `regenerated_from_raw`, `tender_lots`, `plan_items`, `reapplied_steps`, `conflicts`
  (count) and `orphan_events` (count).
- A rerun that commits the same result returns the existing entry. That is how a failed import audit is repaired,
  and why two imports that commit identical state show as one entry. Two imports that commit different state,
  including a recorded step date changed between them, give two entries.

Not chosen:

- **Subscribing audit to the event bus.** Acknowledge, resolution and import publish no event, and bus handler
  failures are swallowed.
- **A transaction across modules.** The module boundary forbids it.
- **Writing the audit entry before the action.** That leaves entries that claim actions which then failed.

## Work units

Every unit runs from `platform/`. No unit installs packages or starts services. Each unit's **Done when** collects
only its own tests, its dependencies' tests, and pre-existing tests it can affect, never a sibling's new tests.
`lint-imports` is part of every gate.

CI forbids skips (`AFI_TESTS_FORBID_SKIPS=1`). Every completion command that collects SQL or Redis tests (U4,
U6a, U6b, and the full gate between waves) therefore runs with `DATABASE_URL` and `REDIS_URL` set to the services
the dispatching session provides. Every other completion command sets them too, so that no pre-existing
integration test it collects can skip.

### U1: audit contract (models, checks, renderer)

- **Module:** `platform/modules/audit`
- **Depends on:** none
- **Files:**
  - `modules/audit/contract.py`;
  - `modules/audit/tests/test_contract.py`;
  - `modules/audit/tests/test_render.py` (new).
- **Change:** every contract item listed under Approach, except the `health()` delegation and the removal of
  `PLANNED`, which stay as they are for U3.
  - `existing_keys` lazily calls `service.existing_keys(keys)`, like the other three functions.
- **Tests:**
  - **In `test_contract.py`:**
    - delete the two stub tests (`:18`, `:31`), because U3 replaces the stub;
    - add `dedupe_key` to the `_event()` helper, and keep the four model tests;
    - add `test_dedupe_key_required_and_bounded`: missing, `""` and 201 characters are refused; 200 characters are
      accepted;
    - add `test_target_must_not_be_empty`;
    - add `test_requires_validation_boundaries`:

      | action | expected |
      | --- | --- |
      | `proc_contracts.step_recorded`, `human.confirmed`, `x.approved`, `x.paid`, `approved` | true |
      | `x.approval_prepared`, `proc_contracts.alert_acknowledged`, `x.confirmed_draft`, `proc_importers.import_run` | false |

    - add `test_check_event_refuses_bf18_without_validation_and_accepts_rejected_validation`;
    - add `test_forbidden_detail_keys_nested_and_case_insensitive`: `{"Name": ...}`, `{"x": {"phone": ...}}` and
      `{"items": [{"cin": ...}]}` are refused; `{"lot_id": ...}` and `{"system_note": ...}` are accepted;
    - add `test_audit_write_failed_message_holds_only_its_four_fields`.
  - **In `test_render.py`:**
    - golden French and Arabic lines for a full event;
    - the variants with no source, no calculation, no validation, and a rejected validation;
    - `test_line_is_single_line_whatever_the_fields_hold`: `\n`, `\r`, `\t`, U+0085, U+2028 and U+2029 in actor,
      target and a source ref; none of the six survives;
    - `+01:00` input is rendered in UTC.
- **Done when:** `pytest modules/audit/tests/test_contract.py modules/audit/tests/test_render.py -rs` and
  `lint-imports` are green.

### U2: the `AUDIT_STORE` setting

- **Module:** `platform/kernel`
- **Depends on:** none
- **Files:** `kernel/config.py`, `kernel/tests/test_config.py`, `.env.example`.
- **Change:**
  - add `audit_store` to `Settings`, next to `events_transport`;
  - add `"audit_store"` to the exact field set at `test_config.py:49-51`;
  - add `"AUDIT_STORE"` to the names `_isolate` removes (`test_config.py:12-13`). From U3 on, conftest forces
    `AUDIT_STORE=memory`, and without this the default assertion would read `memory`;
  - `.env.example` gains `AUDIT_STORE=db`, with a one-line French comment.
- **Tests:** in `test_config.py`, `test_audit_store_default_env_and_invalid`, using the `isolated` fixture:
  - the default is `db`, even with `AUDIT_STORE=memory` set before the fixture runs (`monkeypatch.setenv` first,
    then `_isolate`);
  - `AUDIT_STORE=memory` set after isolation gives `memory`;
  - `AUDIT_STORE=file` is refused by validation.
- **Done when:** `pytest kernel/tests/test_config.py -rs` and `lint-imports` are green.

### U3: service, memory store, health, test isolation

- **Module:** `platform/modules/audit`, plus the root `conftest.py`
- **Depends on:** U1 (models, checks) and U2 (setting)
- **Files:**
  - `modules/audit/service.py`;
  - `modules/audit/adapters/__init__.py` (new, empty);
  - `modules/audit/adapters/memory.py` (new);
  - `modules/audit/contract.py`;
  - `modules/audit/tests/test_service.py` (new);
  - `conftest.py`.
- **Change:**
  - **`service.py`:**
    - `class AuditStore(Protocol)` with:
      - `append(event) -> AuditEvent`, which returns the stored entry, or the existing one when the key is taken;
      - `get(event_id: int) -> AuditEvent | None`;
      - `list(target, module, limit) -> list[AuditEvent]`;
      - `existing(keys: list[str]) -> set[str]`;
      - `ping() -> dict`.
    - `store()` returns the SQL store from a lazy import (`modules.audit.adapters.sql.SqlAuditStore`, which arrives
      in U4), or the memory singleton.
    - `record(event, store=None)`: `check_event`, then `append`.
      - Any exception from the store other than `AuditRejected` is handled per rule 10: one `logger.warning`
        line (action, target, dedupe_key, exception class name), then
        `raise AuditWriteFailed(...) from None`.
    - `get_event`: parse against `^[1-9][0-9]{0,18}$` and `<= 2**63 - 1`, otherwise return `None`.
    - `list_events`: the bounds of rule 8.
    - `existing_keys(keys, store=None)`.
    - `health()`.
    - `_reset_memory_store()`.
  - **`adapters/memory.py`:**
    - `MemoryAuditStore` keeps a list of `(id, dedupe_key, json_str)` and a `dict[dedupe_key, id]` under a
      `threading.Lock`.
    - `append` stores `event.model_copy(update={"id": None, "recorded_at": now}).model_dump_json()`.
    - Every read returns `AuditEvent.model_validate_json(json_str)` with `id` set.
  - **`contract.py`:** `health()` returns `service.health()`. Remove `PLANNED` and the `stub_health` import.
  - **`conftest.py`:**
    - add `os.environ["AUDIT_STORE"] = "memory"` next to `EVENTS_TRANSPORT`, with a comment;
    - add an autouse function-scoped fixture `_fresh_audit_store` that imports `modules.audit.service` and calls
      `_reset_memory_store()`.
- **Tests** (`test_service.py`), on a fresh `MemoryAuditStore()` passed as `store=` unless stated:
  - ids `"1"` then `"2"`, and `recorded_at` set and aware;
  - `test_same_key_returns_existing_entry`: a second record with different details returns the first entry, the
    count stays 1, and `existing_keys` lists the key;
  - `test_bf18_action_without_validation_is_refused_and_not_stored`;
  - `test_stored_history_survives_mutation_of_input_and_output`:
    - mutate the input event's nested `details` after `record`;
    - mutate a returned event's `details`, `calculation.inputs` and `sources[0]`;
    - after each, `get` and `list` give the original values;
  - `test_list_order_filters_and_limit_bounds`: newest first; filter by target, by module, and by both; `limit` 0
    and 1001 raise; 1 and 1000 pass;
  - `test_get_event_bad_ids`: `"abc"`, `"0"`, `"-1"`, `""` and `"9223372036854775808"` give `None`;
    `"9223372036854775807"` gives `None` without raising;
  - `test_existing_keys_empty_and_partial`;
  - `test_store_failure_logs_and_raises_without_the_message`. A store's `append` raises
    `RuntimeError("MARKER-7f3a actor=...")`. Then:
    - `record` raises `AuditWriteFailed`;
    - `"MARKER-7f3a"` is absent from `caplog.text` and from `str()` of the exception;
    - `__cause__ is None` and `__suppress_context__` is true;
    - no log record has `exc_info`;
    - the log holds the action, target, key and `RuntimeError`;
  - `test_health_ok_in_memory`;
  - `test_health_down_reports_error_type_only`: the ping raises with a URL in its message, and the details hold
    only the exception type name;
  - `test_contract_goes_through_the_configured_store`: the contract functions with conftest's `AUDIT_STORE=memory`.
- **Done when:** `pytest modules/audit/tests/test_contract.py modules/audit/tests/test_render.py
  modules/audit/tests/test_service.py kernel/tests/test_config.py app/tests/test_api.py -rs` and `lint-imports`
  are green.
  - `app/tests/test_api.py` is pre-existing. It proves `/health` is still `ok`.

### U4: SQL store, migration `audit_0002`, append-only triggers, README

- **Module:** `platform/modules/audit`
- **Depends on:** U3 (store protocol and behaviour cases)
- **Files:**
  - `modules/audit/adapters/sql.py` (new);
  - `modules/audit/migrations/audit_0002_events.py` (new);
  - `modules/audit/tests/test_store_sql.py` (new);
  - `kernel/tests/test_migrations_all.py`;
  - `README.md`.
- **Change:**
  - **`adapters/sql.py`:** `SqlAuditStore(engine=None)` with a Core table matching the migration.
    - `append`: inside `engine.begin()`, `pg_insert(...).on_conflict_do_nothing(index_elements=["dedupe_key"])
      .returning(id, recorded_at)`. When no row comes back, select the existing row by `dedupe_key`.
    - `get` and `list` select ordered by `id DESC`.
    - `existing` runs `SELECT dedupe_key ... WHERE dedupe_key IN (...)` in chunks of 1000.
    - `ping` runs `SELECT 1 FROM audit.events LIMIT 1`.
    - JSON columns hold `model_dump(mode="json")` values.
    - It issues no UPDATE or DELETE.
    - `psycopg.errors.UndefinedTable` becomes a `RuntimeError` that says to run
      `python -m kernel.migrations upgrade`.
  - **`audit_0002_events.py`:** exactly as under Approach. It keeps a frozen copy of the columns and does not
    import the adapter.
  - **`test_migrations_all.py`:** add `"audit": {"alembic_version", "events"}` to `EXPECTED_RELATIONS`.
  - **`README.md`**, in French:
    - "État des modules" (`:219`): `audit` leaves the stub row and is described: the table, triggers,
      `dedupe_key`, routes, CLI, and the repair pass run by the daily sync;
    - "Ajouter un module" (`:209`): name `modules/identity/` as the stub example;
    - the variables table (`:222`) gains `AUDIT_STORE`;
    - the API section (`:147`) lists `GET /audit/events` and `GET /audit/events/{id}`;
    - state the trigger limit (the owner role).
- **Tests** (`test_store_sql.py`): integration, skipped without a database, using the U3 fixture pattern
  (`temporary_database()`, then `guarded_engine`, then `upgrade`, then `SqlAuditStore(eng)`).
  - The U3 behaviour cases against SQL: ids, the dedupe return, BF18, order, filters, limits, bad ids,
    `existing`, a `date` in `details` round-tripping as an ISO string, and an aware `recorded_at`.
  - `test_concurrent_same_key_stores_one_row`: two threads record one key on two connections.
  - `test_update_delete_truncate_are_refused`: one row inserted, then each statement in its own transaction:
    - `UPDATE audit.events SET actor = 'x'`;
    - `DELETE FROM audit.events`;
    - `TRUNCATE audit.events`;
    - `UPDATE audit.events SET actor = 'x' WHERE id = -1`.

    Each raises `DBAPIError` with `orig.sqlstate == "42501"`, and the row reads back unchanged.
  - `test_downgrade_then_upgrade_round_trip`: the refusal still holds afterwards.
  - `test_unmigrated_database_gives_clear_error`.
- **Done when:** `pytest modules/audit kernel/tests/test_migrations_all.py app/tests/test_schema_isolation.py -rs`
  is green with PostgreSQL reachable and no skip, and `lint-imports` is green.
  - `modules/audit` holds only U1, U3 and U4 tests.

### U5: read-only API route and CLI command

- **Module:** `platform/modules/audit/adapters` and `platform/app`
- **Depends on:** U3
- **Files:**
  - `modules/audit/adapters/http.py` (new);
  - `app/api.py`;
  - `app/cli.py`;
  - `app/tests/test_api_audit.py` (new);
  - `app/tests/test_cli_audit.py` (new).
- **Change:**
  - **`adapters/http.py`:** `router = APIRouter(tags=["audit"])`.
    - `GET /audit/events`: query `target`, `module`, `limit: int = Query(100, ge=1, le=1000)` and
      `lang: Literal["fr","ar"] = "fr"`. It returns `list[AuditEntry]`.
    - `GET /audit/events/{event_id}?lang=`: an `AuditEntry`, or 404.
    - It goes through `modules.audit.contract` only. There is no write method.
  - **`app/api.py`:** import the router and `include_router` it next to the others (`:11-13,31-33`).
  - **`app/cli.py`:** `rassed audit [--target] [--module] [--limit] [--lang]`.
    - It prints `#{id} {line}` per entry, newest first, or `Aucune entrée d'audit.` when there is none.
    - A `ValueError` prints `Refusé : …` to stderr and exits 2.
    - It follows `_stored_alerts` (`app/cli.py:46-60`).
- **Tests:** `TestClient(app)`. Entries are seeded with `modules.audit.contract.record`, and conftest's autouse
  fixture gives an empty store.
  - `test_list_returns_entries_with_one_line_each`;
  - `test_list_filters_by_target_and_module`;
  - `test_limit_bounds`: 0 and 1001 give 422;
  - `test_get_one_and_404`: also `/audit/events/abc` gives 404;
  - `test_lang_ar_returns_arabic_labels`;
  - `test_audit_routes_are_read_only`: POST, PUT, PATCH and DELETE give 405 on both paths;
  - `test_health_audit_is_ok`;
  - `test_cli_audit_lists_lines_and_empty_message`;
  - `test_cli_audit_refuses_bad_limit`.
- **Done when:** `pytest app/tests/test_api_audit.py app/tests/test_cli_audit.py app/tests/test_api.py
  app/tests/test_entry_points.py modules/audit/tests/test_service.py -rs` and `lint-imports` are green.

### U6a: the repository returns the history rows it inserts

- **Module:** `platform/modules/proc_contracts` (adapters only)
- **Depends on:** none
- **Files:**
  - `modules/proc_contracts/adapters/memory.py`;
  - `modules/proc_contracts/adapters/sql.py`;
  - `modules/proc_contracts/adapters/json_files.py`;
  - `modules/proc_contracts/tests/test_save_with_history.py` (new);
  - `modules/proc_contracts/tests/test_stored_alerts_sql.py`.
- **Change:** each adapter gains
  `save_alerts_with_history(changes) -> list[tuple[StoredAlert, list[AlertHistoryEntry]]]`.
  - It returns, for each saved alert, the alert (with its id) and **the history rows inserted by this call**, with
    their ids and `alert_id` set.
  - `save_alerts(changes)` becomes `[a for a, _ in self.save_alerts_with_history(changes)]`, so its behaviour and
    every existing caller stay unchanged.
  - **SQL** (`sql.py:183-202`): in the same transaction, insert each entry with
    `insert(alert_history).values(...).returning(alert_history.c.id)` and `scalar_one()`, one row at a time.
  - **Memory** (`memory.py:37-49`): return the copies it appends.
  - **JSON:** raise `ReadOnlyStore`, like `save_alerts` (`json_files.py:39-40`).
  - `service.py` is not touched here. U6b adds the method to the `Repository` Protocol and calls it.
- **Tests:**
  - `test_save_with_history.py` (memory):
    - a new alert with one entry returns the entry with id 1 and `alert_id` set;
    - an update with no entry returns `[]`;
    - two alerts with two entries each return their own rows, with distinct increasing ids;
    - `save_alerts` still returns the alerts;
    - JSON raises `ReadOnlyStore`.
  - `test_stored_alerts_sql.py`: add `test_save_with_history_returns_inserted_ids`, the same cases on SQL. The
    returned ids equal those `alert_history(id)` reads back.
- **Done when:** `pytest modules/proc_contracts -rs` (with `DATABASE_URL` and `REDIS_URL` set) and `lint-imports`
  are green.

### U6b: proc_contracts writes its entries and owns the repair pass

- **Module:** `platform/modules/proc_contracts`
- **Depends on:** U3 (audit contract and service) and U6a (`save_alerts_with_history`)
- **Files:**
  - `modules/proc_contracts/audit_trail.py` (new);
  - `modules/proc_contracts/service.py`;
  - `modules/proc_contracts/contract.py`;
  - `modules/proc_contracts/tests/test_audit_trail.py` (new);
  - `modules/proc_contracts/tests/test_audit_repair.py` (new).
- **Change:**
  - **`audit_trail.py`:**
    - it imports `from modules.audit import contract as audit` only;
    - `CODE_VERSION` and a logger;
    - `alert_history_key`, `step_key`, `alert_history_event(alert, row, repaired)` and `step_event(rec)`, exactly
      as under Approach;
    - `write(event)`, which calls `audit.record(event)`.
      - It lets `AuditWriteFailed` pass through unchanged.
      - On any other exception it logs one `logger.warning` line holding only action, target, dedupe_key and
        `type(exc).__name__`, then raises `audit.AuditWriteFailed(...) from None` (rule 10).
      - It never uses `logger.exception` or `exc_info`.
  - **`service.py`:**
    - add `save_alerts_with_history` to the `Repository` Protocol (`:16-25`);
    - `repair_audit_trail(...)` as under Approach;
    - **`acknowledge_alert`:** save through `save_alerts_with_history`, take the inserted acknowledged row's id,
      run the targeted pass, and return the saved alert;
    - **`record_event`:** after `:216`, run the event-only pass;
    - **`sync_alerts`:** replace `repo.save_alerts(changes)` at `:398` with `save_alerts_with_history`; `saved` is
      the list of returned alerts and `fresh` the set of every returned row id. After the publish loop
      (`:400-405`), run the full pass with `fresh_history_ids=fresh`, then build and return the report;
    - the existing behaviour, return values and bus events stay unchanged.
  - **`contract.py`:** add `class AuditRepairReport(BaseModel)` with `checked: int` and `written: int`, and
    `def repair_audit_trail() -> AuditRepairReport`, which delegates to the service.
- **Tests:** `InMemoryRepository` and `tests/helpers.py`. Entries are read only through
  `modules.audit.contract.list_events`; the store is empty at each test start (conftest).
  - **In `test_audit_trail.py`:**
    - `test_acknowledge_writes_one_entry_without_the_note`: actor, target, `has_note` true, the note text absent
      from `model_dump_json()`, `repaired` false;
    - `test_refused_acknowledge_writes_nothing`: blank `by`, unknown, already acknowledged and resolved alerts;
    - `test_sync_writes_one_entry_per_history_row`: the first sync on a lot with two active milestones gives two
      `alert_raised` entries with `system_note`, `kind`, `rule_status`, `flags` and `repaired` false;
    - `test_level_change_entry_carries_the_level_note`;
    - `test_seen_again_entry`: replay `test_resolved_alert_that_comes_back_is_seen_again`
      (`test_stored_alerts.py:160`). The entries for that alert are `alert_raised`, `alert_resolved` and
      `alert_seen_again`, in recorded order, one each;
    - `test_resolution_entry_and_article_source`: an alert with a legal reference gets an `article` source with its
      version;
    - `test_control_commission_alert_keeps_classification_and_caveat`: `kind == "legal"`,
      `rule_status == "to_confirm"`, `"complete_file_not_validated" in details["flags"]`;
    - `test_resync_same_day_writes_nothing_new`;
    - `test_backwards_sync_writes_nothing`;
    - `test_record_event_entry_carries_confirmed_validation`: `validation.by == recorded_by`, `decision`
      confirmed, the derive-status calculation, no note;
    - `test_refused_step_writes_nothing`;
    - `test_entries_do_not_leak_between_tests`: two tests, each asserting the entry for history id 1 of its own
      repository;
    - `test_every_entry_passes_check_event_and_has_only_the_listed_keys`.
  - **In `test_audit_repair.py`:** monkeypatch `modules.audit.contract.record` to raise on its first call only.
    - `test_failed_acknowledge_audit_is_closed_by_next_sync_without_duplicate`:
      - the acknowledge raises;
      - the alert is stored as acknowledged;
      - there is no entry for its history row;
      - the log names the action, the target and the key;
      - the next `sync_alerts` writes it exactly once, with `repaired: true`;
      - a further sync and `repair_audit_trail()` write nothing.
    - `test_old_row_closed_after_complete_file_is_marked_repaired`:
      1. Sync day 0 on a lot whose control-commission alert carries `complete_file_not_validated`, with `record`
         failing on its first call, so the raised row has no entry.
      2. Confirm `commission_file_complete` with `record_event`. Its event-only pass writes the step entry only.
      3. Sync the same day 0 again. The flag clears, and the alert is saved with no new history row.
      4. The old raised row's entry is written by this pass with `repaired: true`, and its `flags` reflect the
         current alert.
      5. No entry has `repaired: false` unless its `history_id` was returned by `save_alerts_with_history` in the
         same call.
    - `test_audit_failure_log_carries_no_exception_text`: `record` raises
      `RuntimeError("MARKER-91c2 by=...")`. Then:
      - the acknowledge raises `AuditWriteFailed`;
      - `"MARKER-91c2"` is absent from `caplog.text` and from `str()` of the exception;
      - no record has `exc_info`;
      - `__cause__ is None`.
    - `test_sync_failing_midway_is_completed_by_rerun_without_duplicate`: it fails on the second record; the rerun
      on the same day leaves exactly one entry per history row.
    - `test_failed_step_audit_is_closed_by_next_sync`: the step entry is identical in content to an immediate one.
    - `test_repair_backfills_history_written_before_audit_existed`: history and steps created with `record`
      patched to a no-op; `repair_audit_trail()` reports and writes all of them.
- **Done when:** `pytest modules/proc_contracts modules/audit/tests/test_service.py -rs` (with `DATABASE_URL` and
  `REDIS_URL` set) and `lint-imports` are green. The existing proc_contracts tests pass unchanged.

### U7: proc_importers writes its entry

- **Module:** `platform/modules/proc_importers`
- **Depends on:** U3
- **Files:** `modules/proc_importers/service.py`, `modules/proc_importers/tests/test_import_audit.py` (new).
- **Change:** in `run_import` (`service.py:25-32`), after `replace_all` returns and the report is built:
  1. read the committed state back with `contracts.list_tenders()` and `contracts.list_plan()`;
  2. compute the run id exactly as under Approach;
  3. record the entry;
  4. return the report.
  - It imports `modules.audit.contract` (and the proc_contracts contract it already uses) only.
  - Its local `_write(event)` helper follows rule 10 exactly like U6b's `write`: it lets `AuditWriteFailed` through,
    otherwise logs one warning and raises `AuditWriteFailed` from None.
- **Tests:** monkeypatch `modules.proc_contracts.contract.replace_all` (returns a `ReplaceReport` with two
  conflicts and one orphan), `.list_tenders` and `.list_plan`, so no database is needed. The conftest synthetic
  clean files are read for real as inputs.
  - `test_import_writes_one_entry_with_counts_only`: counts only, the two document sources, no lot id in the
    entry;
  - `test_failed_import_writes_nothing`;
  - `test_failed_import_audit_is_closed_by_rerun_without_duplicate`: `record` raises once; the rerun writes one
    entry, and a third run returns it;
  - `test_different_result_gives_a_different_run`: a different `ReplaceReport` gives a second entry;
  - `test_same_day_imports_with_different_recorded_commission_file_date_give_two_entries`:
    - both runs have the same `as_of`, the same input files and identical `ReplaceReport`s;
    - the read-back lots differ only in one lot's `commission_file_complete`;
    - the result is two entries with different `run_id`s;
  - `test_audit_failure_log_carries_no_exception_text`: the same assertions as U6b's, with marker `MARKER-5d10`.
- **Done when:** `pytest modules/proc_importers modules/audit/tests/test_service.py -rs` and `lint-imports` are
  green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U6a | No dependency. U1 has the `modules/audit` contract and its tests. U2 has `kernel/config.py`, `kernel/tests/test_config.py` and `.env.example`. U6a has the three proc_contracts adapters and two proc_contracts tests. No shared file |
| 2 | U3 | Needs U1 and U2. It is the only unit that touches `modules/audit/service.py`, `adapters/memory.py` (audit) and `conftest.py`. `modules/audit/contract.py` passes from U1 to U3 along that edge |
| 3 | U4, U5, U6b, U7 | U4, U5 and U7 need U3; U6b needs U3 and U6a. Their files are disjoint. U4 has the audit SQL adapter, the migration, its test, `test_migrations_all.py` and `README.md`. U5 has `modules/audit/adapters/http.py`, `app/api.py`, `app/cli.py` and two app tests. U6b has `audit_trail.py`, `service.py`, `contract.py` and two tests of proc_contracts. U7 has proc_importers |

U5, U6b and U7 do not need U4, because the suite runs on the memory store and the SQL path is proved by U4. U6a
touches no file that U6b touches.

## Test strategy

- The spec is rules 1 to 9 and the entry definitions. Each rule names its test, and the tests assert observable
  behaviour:
  - the refused statement and its SQLSTATE;
  - the dedupe return;
  - nothing stored after a refusal;
  - the exact rendered line;
  - the absence of note text;
  - a gap closed with no duplicate.
- The memory and SQL stores share the behaviour cases (U3 written, U4 re-run on SQL).
- Commands, from `platform/`: `lint-imports`, then `pytest -rs`. CI has PostgreSQL and
  `AFI_TESTS_FORBID_SKIPS=1`, so U4's integration tests must run there.
- No test needs AFI's files.
- Not deterministic: ordering between two processes that write at the same instant. The identity column keeps ids
  unique, and no cross-process order is promised.

## Edge cases

- **Empty store:** `[]`, the CLI's empty message, and `None` from `get_event`.
- **Limit:** exactly 1 and 1000 pass; 0 and 1001 are refused, with `ValueError` in the service and 422 in the API.
- **A non-decimal or overflowing id:** `None` and 404, never a 500.
- **The same key with different content:** the first entry wins and is returned.
- **A BF18 action with `decision="rejected"`:** stored, because a human refusal is a validation.
- **`x.approval_prepared`:** not BF18.
- **A same-day re-sync:** no new entry.
- **A backwards sync:** no entry and no pass.
- **A sync that changes nothing:** no entry. Nothing in the history was committed.
- **An acknowledgement whose retry is refused** (the action is already committed): the next sync closes the gap.
- **An acknowledge note made only of spaces:** `has_note` false.
- **A naive `at` or `recorded_at` from a store:** treated as UTC.
- **`details` with a `date`:** an ISO string in both stores.
- **U+2028 in a client-supplied `by`:** one line on screen; the stored `actor` keeps the original text.
- **The JSON read-only store:** the actions raise `ReadOnlyStore` before any audit write.
- **An UPDATE matching no row:** still refused.
- **The first sync on an existing database:** back-fills every past history row and step, once.
- **Two identical imports:** one entry. A different committed result gives a new entry.

## Project rules

- **Numbers from code.** The audit stores what code computed and computes nothing itself. No model is called.
- **Humans decide (BF18).**
  - `step_recorded`, the one confirmed human decision on `main`, carries a `Validation` naming who confirmed it.
  - `record` refuses BF18-named actions that have none.
  - Acknowledging an alert sends, approves and notifies nothing, so it carries no validation.
  - Nothing here awards, approves, signs, notifies or pays.
- **Data protection.** No model call. `details` holds ids, codes, counts, dates and code-generated system notes.
  - Rule 5 refuses the usual personal and free-text keys.
  - Human notes, alert messages and lot labels are never copied.
  - The import entry holds counts and a digest, not data.
  - `actor` carries the client's `by` / `recorded_by` until #7, as the ruling decided.
- **Citations.** An alert's article source carries its version, and its rule id and `kind` / `rule_status` labels
  (legal, contractual, internal or recommendation; active, to_confirm or inactive) are kept on every alert entry.
- **Languages.** The line exists in French and Arabic. The README is in French. Identifiers stay in English.
- **Module boundaries.**
  - proc_contracts and proc_importers import `modules.audit.contract` only.
  - audit imports no module.
  - `app` mounts the router.
  - The root `conftest.py` resets the audit store from outside the linted packages.
- **No secret.** `AUDIT_STORE=db` in `.env.example` is not a secret.

## Interaction surface

- **`modules.audit.contract`:** no consumer today. After this change, proc_contracts (`audit_trail.py`,
  `service.py`), proc_importers (`service.py`), `modules/audit/adapters/http.py`, `app/cli.py`, `app/api.py`
  (`/health/audit`, `app/api.py:36-37`), and the root `conftest.py`.
- **`AuditEvent`:** the required `dedupe_key` breaks every construction without it. The only existing one is
  `modules/audit/tests/test_contract.py`, updated in U1.
- **The proc_contracts contract:** it gains `repair_audit_trail` and `AuditRepairReport`. Nothing else changes in
  its public surface. The routes `http.py:44-48,76-88`, the CLI `app/cli.py:62-70,88-97` and the worker
  `app/worker.py:66-72` keep their signatures.
  - New failure mode, by design (rules 7 and 10): an audit write failure surfaces as `AuditWriteFailed` after the
    state change, and the next sync repairs it.
- **The proc_contracts repository** (U6a): every adapter gains `save_alerts_with_history`, and `save_alerts` keeps
  its signature and result. Its callers and the existing tests that call it directly are unaffected.
- **Sync cost:** each sync now reads every alert's history and every step, plus one `existing_keys` query. With
  the current data that is a few hundred alerts. It scales linearly. Non-blocking; see the risks.
- **`/health`:** a real `audit` status. In production, a missing table or an unreachable database gives `down`, so
  `/health` reports `degraded`. Under tests it is `ok` (memory).
- **Schema:** `audit.events`, `audit.refuse_change()` and two triggers.
  - The inventory test gains the table.
  - Schema isolation stays green, because the migration names only `audit.`.
  - The round-trip and no-op upgrade tests exercise the downgrade.
- **Roles:** no auth on any route until #7. The audit routes are open like the others, which is acceptable only
  because `details` holds no personal data.
- **Events and jobs:** the daily job now runs the repair pass through `sync_alerts`. No new bus event.
- **Screens:** none yet. The API returns `line` in French or Arabic.

## Risks and open questions

- No `BLOCKING` question. Both rulings settled scope, identity, data protection and the failure policy.
- **Import run id:** no import run id exists on `main`. Per the round-2 ruling, the run id is a digest of the state
  read back after the commit (see Approach).
  - Under `RASSED_TENDER_SOURCE=json`, a developer-only setup, the read-back sees the JSON files rather than
    PostgreSQL.
- Non-blocking: `CODE_VERSION` is the package version, which has never been bumped, so it cannot tell two builds
  apart. A build-time git SHA is a follow-up.
- Non-blocking: `kind`, `rule_status` and `flags` on a repaired alert entry reflect the alert when the gap was
  closed. `repaired: true` says so. Storing them on the history row would need a proc_contracts migration.
- Non-blocking: the repair pass is linear in history size. A high-water mark per writer is the follow-up if
  history grows past a few thousand rows.
- Non-blocking: the owner role can disable the triggers until per-module roles exist.
- Non-blocking: the Arabic labels should be checked by an Arabic speaker.
- Open blocker issues: #2 and #3 are closed. #7 is open and is not a prerequisite, by ruling.

## Verification

1. Quality gates, from `platform/`: `lint-imports`, then `pytest -rs` with PostgreSQL and Redis up and
   `AFI_TESTS_FORBID_SKIPS=1`.
2. The real path:
   1. `python -m kernel.migrations upgrade`.
   2. `rassed import-afi`.
   3. `celery -A app.worker call proc_contracts.daily_alerts`.
   4. `rassed ack <id> --by <opaque-id> --note "..."`.
   5. `rassed record-step ... --by <opaque-id> --confirm`.
   6. `rassed audit --limit 30`. Expect one line each for the import, every raised alert, the acknowledgement,
      and the step with `validé par`.
   7. Run the job again: no new line.
   8. `curl /audit/events?lang=ar`: Arabic labels.
   9. In `psql`, `DELETE FROM audit.events;` fails with `append-only`.
3. A regression after merge would show as:
   - `/health` degraded with `audit: down`;
   - a committed acknowledgement with no line after the next daily job;
   - two lines for one history row;
   - a note or name in `details`.

## Notes for the pull request

- **Unverified names, until #7 lands.** Entries built from the `by` and `recorded_by` request fields (alert
  acknowledgements and confirmed steps, `actor_kind` `user`, and `Validation.by` on steps) carry whatever name the
  client sent. Nothing authenticates them yet. The PR body must say so in plain words.
- The audit routes have no auth, like every route on `main`.
- The first daily sync after deploy back-fills entries for all existing alert history and recorded steps, with
  `repaired: true` on the alert entries.
- `python -m kernel.migrations upgrade` must run before deploy. Without it, `/health` reports `audit: down` and
  every audited action raises `AuditWriteFailed` after its commit.

## Out of scope

- Authenticated actors and roles on the audit routes: #7.
- Entries for modules not built yet: each writes its own in its own issue, with its own committed-state key.
- An audit screen.
- Database role separation.
- A persisted import-run table.
- Classification columns on alert history rows.
- A transactional outbox.
- Retention, export and hash chaining.

## Design review

Codex round 1 (`gpt-6.1-sol`, effort `max`), both runs read-only on plan commit `b4e3af5`. The decision-maker
ruled on the red-team blocker in issue comment 7220013386.

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** DO NOT IMPLEMENT.

**Raised and fixed:**

- **Red team, blocker (permanent audit gaps).** The old rule 6 committed the action and then failed loudly when the
  audit write failed. Nothing could repair the gap: a retried acknowledgement is refused (`service.py:438-439`), and
  a rerun sync sees committed changes as unchanged.
  - Reworked per the ruling. `dedupe_key` is required and unique, and `record` is idempotent (rule 3).
  - Every proc_contracts entry derives from a committed row: the alert history id or the recorded step id.
  - One `repair_audit_trail` pass both writes entries after a commit and closes gaps, and `sync_alerts`, and
    therefore the daily worker, ends with it (rule 7).
  - The import key is a digest of the committed result.
  - The transient per-sync summary entry (`alerts_synced`) is dropped, because it could not be rebuilt from
    committed state.
  - New tests: `test_audit_repair.py` (four cases) and the U7 rerun case.
- **Red team, major (aliasing in the memory store).** The memory store now keeps JSON strings and parses on every
  read. Test: `test_stored_history_survives_mutation_of_input_and_output`.
- **Red team, major (classification and caveats dropped).** Alert entries keep `kind`, `rule_status` and `flags`.
  The control-commission case, with no legal reference, is tested. `repaired` says when the classification was read
  after the fact.
- **Audit and red team, minor (Unicode separators).** Rendering strips `Cc`, `Zl` and `Zp`, with U+0085, U+2028 and
  U+2029 in the test.
- **Audit, major (`kernel/tests/test_config.py:49` asserts the exact settings fields).** Added to U2, with a
  test of the new setting.
- **Audit, major (no `seen_again` audit test).** `test_seen_again_entry` was added (now in U6b).
- **Audit, major (units too large).** Split into seven units of at most six files: the contract, the setting and
  the service are separate units, and the README moved to U4. The waves were re-derived.
- **Audit, minor (gates that collect a sibling's tests).** Every **Done when** now names only the unit's own tests,
  its dependencies' tests, and pre-existing tests it can affect.

**Found while reworking:** the suite's shared memory store would have let a key from an earlier test (history ids
restart at 1 in each `InMemoryRepository`) hide a missing entry. Rule 9 adds an autouse reset in the root
conftest, with a test.

**Raised and rejected:** none.

**Deviation from the ruling's wording:** "the import run id" does not exist on `main`. The digest of the committed
import result is used as the run id, and this is listed under Risks for the decision-maker.

**Could not be checked (round 1):** the SQL triggers and the runtime behaviour, which are not built yet.

### Round 2 (final)

Codex round 2 (`gpt-6.1-sol`, effort `max`), both runs read-only on plan commit `f7945b5`. The decision-maker
ruled on the majors. No further audit round runs.

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** SOUND WITH FIXES. No blocker.

**Raised and fixed:**

- **Audit and red team, major (the import digest could collapse different committed results).** `replace_all`
  merges recorded step dates into the lots it commits (`proc_contracts/service.py:36-46`). Inputs plus report
  could therefore be identical while the committed lots differ.
  - Per the ruling, the importer now reads the committed lots and plan back through the proc_contracts contract
    and digests them canonically.
  - New test: `test_same_day_imports_with_different_recorded_commission_file_date_give_two_entries` (U7).
- **Audit and red team, major (an old history row marked fresh by the shared midnight timestamp).** The timestamp
  heuristic is dropped, per the ruling.
  - New unit U6a: the repository's `save_alerts_with_history` returns the ids it inserted, in memory and in SQL.
  - `repaired` is false only for those ids, in that same call (U6b).
  - New test: `test_old_row_closed_after_complete_file_is_marked_repaired` (U6b). It runs the failed audit, the
    complete-file confirmation, and the same-day sync.
- **Red team, major (exception logging could leak audit payloads).** SQLAlchemy errors include statement
  parameters. Per the ruling, rule 10 replaces `logger.exception`:
  - one warning line holding action, target, `dedupe_key` and the exception class name;
  - `AuditWriteFailed` raised `from None`;
  - marker tests in U3, U6b and U7.
- **Audit major and red-team minor (the `isolated` fixture did not clear `AUDIT_STORE`).** U2 now adds
  `AUDIT_STORE` to `_isolate`, and its default test sets the variable before isolating.

**Accepted as is (ruling):** U3 has six files, one of them an empty `__init__.py`.

**Added at the dispatcher's request:**

- The env note on completion commands (`DATABASE_URL` and `REDIS_URL` set, because CI forbids skips).
- The "Notes for the pull request" section, which covers unverified names until #7.

**Waves after round 2:**

1. U1, U2, U6a.
2. U3.
3. U4, U5, U6b, U7.

**Raised and rejected:** none.

**Could not be checked (round 2):** the proposed tests, the SQL triggers, the concurrency and the runtime
behaviour, which are not built yet.
