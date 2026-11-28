# Drafts store: a test-only reset through the contract

- **Issue:** #145
- **Status:** Draft
- **Kind / product:** features · rassed (labels on the issue: `enhancement`, `rassed`, `wave-2`)
- **Modules touched:** `platform/modules/proc_drafts`, `platform/modules/proc_assistant/tests`, `platform/app/tests`
- **Plan item:** none (follow-up found while building the briefing agent)
- **Base:** `origin/main` at `a63f4be`
- **Date:** 2026-11-28

This is a small change: one function behind the contract, one refusal error, one new test file, and two
consumer test files switched over. Two work units, two waves.

## Context

The trust gate (`proc_drafts`) keeps drafts in a process-wide memory store whenever `DRAFTS_STORE=memory`, which
the whole test suite sets. Tests inside `proc_drafts` and in `app/tests` can empty that store by calling the
private `service._reset_memory_store()`. Tests inside another module cannot: import-linter lets a module reach
another module only through its `contract.py`. So the briefing agent's reminder tests give every test a fresh
alert id from a counter, filter every read by that id, and leave their pending drafts in the store for whatever
test runs next.

The issue asks for a supported, test-only entry point: "A test in any module can start from an empty drafts store
through a supported, test-only entry point, and nothing in production code can call it." The scope ruling (last
comment on the issue, binding) adds: it clears the memory store only and refuses with a clear error when the
configured store is the database, never issuing a destructive statement; it is reachable through
`modules.proc_drafts.contract` under a name that says it is for tests; a source scan over `platform/`, tests
excluded, proves no production code calls it, as the rule-confirmation work does for `confirm_rule`; the reminder
tests and any other test that creates drafts through the contract and leaves them behind switch to it. A reset for
any other store is out.

## Current state

All paths are relative to `platform/`, read in the worktree of fresh `origin/main`.

- `kernel/config.py:173`: `drafts_store: Literal["db", "memory"] = Field("db", validation_alias="DRAFTS_STORE")`.
  The default is the database; `conftest.py:28` sets `os.environ["DRAFTS_STORE"] = "memory"` for the whole suite.
- `modules/proc_drafts/service.py:19-20`: the memory store is a module global, `_memory = None`, guarded by
  `_memory_lock`.
- `modules/proc_drafts/service.py:33-34`: `_store_name()` returns `get_settings().drafts_store`, read on every call
  (`get_settings` is cached; tests that change the variable call `get_settings.cache_clear()`).
- `modules/proc_drafts/service.py:37-46`: `store()` builds the `MemoryDraftStore` lazily under the lock when the
  name is `"memory"`, otherwise returns a new `SqlDraftStore()` each call.
- `modules/proc_drafts/service.py:53-56`: `_reset_memory_store()` sets `_memory = None` under the lock. It does not
  look at the configured store and never touches SQL. It is not exported by the contract.
- `modules/proc_drafts/adapters/memory.py:12-16`: the memory store holds `_drafts: dict[int, str]` and
  `_events: list[str]`; nothing else (no files on disk). `memory.py:25`: `new_id = len(self._drafts) + 1`, so a fresh
  store numbers drafts from 1 again.
- `modules/proc_drafts/adapters/sql.py:88-90`: `SqlDraftStore.__init__` takes `engine or get_engine()`. The SQL
  store has no delete or truncate path at all.
- `modules/proc_drafts/contract.py:106-115`: `DraftError(Exception)` ("messages are French and hold no field
  value"), `DraftNotFound(DraftError)`, `DraftRejected(DraftError)`.
- `modules/proc_drafts/contract.py:118-124` (and every function down to `health` at `:183-185`): contract functions
  are thin wrappers that import `service` inside the function body and delegate. There is no `__all__`.
- `modules/proc_assistant/service.py:27`: the reminder path calls `drafts.reminder_from_alert(...)` through the
  contract.
- `pyproject.toml:70-82`: the independence contract lists `modules.proc_drafts` and `modules.proc_assistant`, with
  `ignore_imports = ["modules.** -> modules.*.contract"]`. Module tests live inside these packages, so a test in
  `modules/proc_assistant/tests` may import `modules.proc_drafts.contract` and nothing else of `proc_drafts`.
  `app/` is not in the list, which is why app tests may import any service. `app/tests/test_architecture.py:4,12`
  runs `lint_imports` inside pytest.
- `modules/proc_rules/tests/test_confirm.py:17` (`PLATFORM = Path(__file__).parents[3]`), `:455`
  (`confirm_rule_uses`, an `ast.walk` scan flagging imports, aliases, attributes, bare names and
  `getattr`/`hasattr` with the name as a constant), `:482` (`test_the_scan_flags_every_evasion`), `:491`
  (`test_the_scan_leaves_innocent_sources_alone`), `:495` (`test_confirm_rule_is_called_only_from_the_cli`: rglob
  over `platform/`, skipping any path with a part in `("tests", ".venv", "node_modules", "__pycache__")` plus an
  allowlist of the definition, the contract and the CLI, then `assert offenders == []`).
- `kernel/pytest_skip_gate.py:1,12`: with `AFI_TESTS_FORBID_SKIPS=1` (set in CI), a skip without the `afi_data` or
  `dalila_dump` keyword fails the session.

Consumers that create drafts through the contract (exhaustive grep of `proc_drafts`, `create_draft`,
`reminder_from_alert`, `opening_*_from_tender` and `/drafts` across `platform/`):

| File | Creates real drafts? | Resets today? | Workaround |
| --- | --- | --- | --- |
| `modules/proc_assistant/tests/test_reminder.py` | yes, via `service.brief` -> `reminder_from_alert` | no | `ALERT` class `:22-23`, `ALERT_IDS = itertools.count(7000)` `:34`, autouse `fresh_alert` `:37-39`, `memory_store` docstring `:44`, filtered `drafts_of_alert()` `:59-60`, `ALERT.id` at `:39, 47, 60, 64, 76, 106, 111` |
| `app/tests/test_briefing_end_to_end.py` (API tail) | yes, via `POST /assistant/briefing` | no | `ALERT_IDS = itertools.count(9100)` `:401`, fixture `stored_alert` `:404-416` takes `next(ALERT_IDS)`, reads filtered by `target=f"alert:{stored_alert}"` at `:426` and `:438` |
| `app/tests/test_api_drafts.py` | yes | yes, `drafts_service._reset_memory_store()` `:22, :31` | none (app test, may import the service) |
| `app/tests/test_api_execution.py` | yes (penalty letter) | yes, `:16-21` | none |
| `modules/proc_execution/tests/test_service.py` | no: `create_draft` is monkeypatched `:141, :154` | n/a | none |
| `modules/proc_assistant/tests/test_service.py` | no: every acting function is spied `:317-322` | n/a | relative `before`/after compare `:327, :337` |
| `modules/proc_drafts/tests/*` | yes, on an explicit `MemoryDraftStore()` fixture | n/a | none |

No test was found that relies on a draft left behind by another test.

**What does not exist:**

- No reset is exported by any module's `contract.py` today, in any module. Every memory reset in the repo is a
  private service function (`proc_drafts/service.py:53`, `audit/service.py:49`, `proc_rules/confirmations.py:54`,
  `proc_execution/service.py:57`, `dalila_sources/indexing.py:42`, `proc_legal/service.py:68` `_reset_memory`), none
  checks the configured store, and none has "for tests" in its name. `proc_watch`, `proc_contracts`, `insights` and
  `proc_assistant` have none.
- No helper answers "is the memory store active?" other than the private `_store_name()`.
- No `clear()` on `MemoryDraftStore`, no delete path on `SqlDraftStore`.
- No autouse drafts reset in the root `conftest.py` (it has `_fresh_audit_store` `:104` and
  `_fresh_rule_confirmations` `:113` only), and no `conftest.py` under any `modules/*/tests`.
- No "only tests may call X" scan other than the `confirm_rule` one, and that scan lives in `proc_rules` tests,
  which `proc_drafts` tests may not import (import-linter forbids `modules.proc_drafts.tests -> modules.proc_rules.tests`).

## Approach

Add `reset_memory_store_for_tests()` to `proc_drafts`, in the service with the same name re-exported by a contract
wrapper, and a new refusal error `DraftStoreResetRefused(DraftError)` in the contract. The service function checks
the configured store first: anything but `"memory"` raises the refusal before any other work; on `"memory"` it calls
the existing `_reset_memory_store()`, so the next call builds an empty store. Then the two tests that work around
the missing reset call it from their fixtures, before and after each test, and drop their id counters.

Why not the house pattern alone: the house pattern is a private `_reset_memory_store` in the service, called
directly by app tests and the root conftest. That door is closed to a test inside another module by import-linter,
which is the whole problem. A `testing.py` module like `modules/identity/testing.py` has the same limit. The
contract is the only door, so the reset goes there, with a public name that says what it is for, and the scan is
what keeps production code out. The private `_reset_memory_store` stays as it is for its current callers.

Rejected: checking `"pytest" in sys.modules` inside the reset (brittle, and the ruling makes the scan the guard);
an autouse drafts reset in the root conftest (outside the ruling's scope, see Out of scope); a shared scanner moved
to `kernel` (it would touch `proc_rules` tests; the scanner is copied, about fifteen lines, and generalised to a
name argument).

### Guarantees, one rule and one test each

- **G1 (empties):** after `reset_memory_store_for_tests()` on the memory store, no draft and no draft event created
  before the call is visible through the contract, and the next draft gets id 1.
  Test: `modules/proc_drafts/tests/test_reset.py::test_reset_empties_the_memory_store`.
- **G2 (refuses on the database):** when the configured store is not `"memory"`, the reset raises
  `DraftStoreResetRefused`, never constructs a `SqlDraftStore` (so no connection and no statement), and leaves the
  memory store's drafts untouched. Test: `test_reset.py::test_reset_refuses_on_the_database_store`.
- **G3 (reachable through the contract):** the reset and its error are attributes of `modules.proc_drafts.contract`,
  and a test inside another module calls it with `lint-imports` still green.
  Tests: `test_reset.py::test_reset_and_its_error_are_on_the_contract` and
  `app/tests/test_architecture.py` (existing, runs `lint_imports`) once U2 lands in `proc_assistant` tests.
- **G4 (only tests call it):** no `.py` file under `platform/` references the name `reset_memory_store_for_tests`
  by import, alias, attribute, bare name or `getattr`/`hasattr` constant, except `modules/proc_drafts/service.py`,
  `modules/proc_drafts/contract.py`, files inside a directory named `tests`, and files named `conftest.py`.
  Test: `test_reset.py::test_reset_is_called_only_from_tests`, backed by
  `test_the_scan_flags_every_evasion` and `test_the_scan_leaves_innocent_sources_alone`, and by a non-vacuity
  assertion inside the main test (it scanned `app/api.py` and found the name in the two allowed files).
- **G5 (consumers start empty):** each test of `test_reminder.py` and of the API tail of
  `test_briefing_end_to_end.py` starts and ends with an empty drafts store; their "no draft" assertions read the
  whole store, unfiltered, so removing the reset makes them fail.
  Tests: `modules/proc_assistant/tests/test_reminder.py::test_reading_roles_only_are_refused`,
  `::test_the_same_alert_twice_returns_the_same_draft`,
  `app/tests/test_briefing_end_to_end.py::test_reading_role_gets_briefing_but_not_reminder`.

## Work units

### U1: the reset, its refusal and its tests (proc_drafts)

- **Module:** `platform/modules/proc_drafts`
- **Depends on:** none
- **Files:** `platform/modules/proc_drafts/contract.py`, `platform/modules/proc_drafts/service.py`,
  `platform/modules/proc_drafts/tests/test_reset.py` (new). Exhaustive.
- **Change:**
  1. `contract.py`, after `DraftRejected` (`:114-115`): add
     `class DraftStoreResetRefused(DraftError):` with the docstring "The tests-only reset runs on the memory store
     only; the database store is never emptied." After `health` (end of file), add the wrapper, same lazy pattern
     as the others:
     ```python
     def reset_memory_store_for_tests() -> None:
         """Tests only: empty the memory drafts store. Refused when the configured store is the database."""
         from modules.proc_drafts import service
         service.reset_memory_store_for_tests()
     ```
  2. `service.py`: import `DraftStoreResetRefused` in the existing `from modules.proc_drafts.contract import (...)`
     block, and after `_reset_memory_store` (`:53-56`) add:
     ```python
     def reset_memory_store_for_tests() -> None:
         if _store_name() != "memory":
             raise DraftStoreResetRefused(
                 "Réinitialisation refusée : le magasin de brouillons configuré n'est pas la mémoire.")
         _reset_memory_store()
     ```
     The check comes first and nothing else runs on refusal: no call to `store()`, no SQL import. Do not change
     `_reset_memory_store`, `store()` or any other function.
  3. `tests/test_reset.py` (new). Import the module under test only through
     `from modules.proc_drafts import contract as drafts` for the behaviour tests (they exercise the door other
     modules use); `from modules.proc_drafts.adapters import sql as sql_adapter` is allowed for the spy in G2. Each
     test sets the store with `monkeypatch.setenv("DRAFTS_STORE", ...)` followed by `get_settings.cache_clear()`
     (from `kernel.config`), and an autouse fixture clears the settings cache and calls the reset on the memory
     store after each test so nothing leaks. No database is needed and nothing may be skipped. Tests:
     - `test_reset_empties_the_memory_store` (G1): create two drafts with `drafts.create_draft` (two different
       targets, kind `"reminder_letter"`, minimal invented fields; look at `tests/test_service.py`'s
       `reminder_fields` helper for a valid field set, and copy the field dict rather than importing it if that
       import would be awkward), validate or discard one so it has two events, keep their ids; call
       `drafts.reset_memory_store_for_tests()`; assert `drafts.list_drafts() == []`, `drafts.get_draft(id) is None`
       for both ids; create one more draft and assert its id is 1 and its history is exactly `["created"]`.
     - `test_reset_on_an_empty_store_is_harmless`: reset twice in a row on a fresh store, then `list_drafts() == []`.
     - `test_reset_refuses_on_the_database_store` (G2): with the memory store, create a draft and keep its id; set
       `DRAFTS_STORE=db` and clear the settings cache; replace `sql_adapter.SqlDraftStore` with a stand-in whose
       constructor appends to a list (monkeypatch); assert `pytest.raises(drafts.DraftStoreResetRefused)` and that
       it is a `drafts.DraftError`; assert the constructor list is empty; switch back to `memory`, clear the cache,
       and assert `drafts.get_draft(id)` still returns the draft.
     - `test_reset_and_its_error_are_on_the_contract` (G3): `callable(drafts.reset_memory_store_for_tests)` and
       `issubclass(drafts.DraftStoreResetRefused, drafts.DraftError)`; and the refusal message is non-empty French
       text containing no store URL (assert `"://" not in str(err)`).
     - The scan (G4): copy the scanner shape of `modules/proc_rules/tests/test_confirm.py:455` into a function
       `uses(source: str, name: str) -> list[str]` (imports with or without alias, `import a.b.name`, attribute
       access, bare name, `getattr`/`hasattr` with the name as a constant). Constant `NAME =
       "reset_memory_store_for_tests"`, `PLATFORM = Path(__file__).parents[3]`.
       - `test_the_scan_flags_every_evasion` (parametrized, at least: `from modules.proc_drafts.contract import
         reset_memory_store_for_tests`, the same with `as r`, `from modules.proc_drafts import contract as d` then
         `d.reset_memory_store_for_tests()`, `f = d.reset_memory_store_for_tests`, `getattr(d,
         "reset_memory_store_for_tests")()`, `hasattr(d, "reset_memory_store_for_tests")`, a bare name call).
       - `test_the_scan_leaves_innocent_sources_alone` (parametrized: the name only in a string or a comment,
         `_reset_memory_store()`, a different name with the same prefix such as `reset_memory_store_for_testsuite`).
       - `test_reset_is_called_only_from_tests`: rglob `*.py` under `PLATFORM`; skip a path if any part is in
         `("tests", ".venv", "node_modules", "__pycache__")` or its name is `conftest.py`, or it is one of the two
         allowed files `modules/proc_drafts/service.py` and `modules/proc_drafts/contract.py`; collect offenders;
         `assert offenders == []`. Non-vacuity in the same test: assert `PLATFORM / "app/api.py"` was among the
         scanned files, and that `uses(...)` flags both allowed files (so the scanner sees the real definitions).
  - No issue number in code or comments.
- **Tests:** the seven tests above in `modules/proc_drafts/tests/test_reset.py`. Before U1 they all fail
  (`AttributeError` on the contract, or the module does not import); after, they pass.
- **Done when:** from `platform/`, `pytest modules/proc_drafts app/tests/test_architecture.py -rs` is green and
  `lint-imports` passes.

### U2: the two consumer tests switch to the reset

- **Module:** `platform/modules/proc_assistant/tests`, `platform/app/tests`
- **Depends on:** U1 (calls `drafts.reset_memory_store_for_tests`)
- **Files:** `platform/modules/proc_assistant/tests/test_reminder.py`,
  `platform/app/tests/test_briefing_end_to_end.py`. Exhaustive. Both may also be touched by the legal-assistant
  work running on main, so keep the edit to the lines listed here and change nothing else.
- **Change, `test_reminder.py`:**
  1. Delete `import itertools` (`:3`) if nothing else uses it (today only `:34` does).
  2. Replace the `ALERT` class (`:22-23`) with a constant `ALERT_ID = 7000`; delete `ALERT_IDS` (`:34`) and the
     `fresh_alert` fixture (`:37-39`).
  3. `memory_store` (`:42-49`): drop the `fresh_alert` parameter; new docstring "The trust gate on its memory store,
     emptied before and after each test."; after `monkeypatch.setenv(...)` and `get_settings.cache_clear()` call
     `drafts.reset_memory_store_for_tests()`; after `yield`, call `drafts.reset_memory_store_for_tests()` before the
     final `get_settings.cache_clear()`. The order matters: the reset reads the configured store, so it runs after
     the variable is set and the cache cleared.
  4. Replace `ALERT.id` with `ALERT_ID` at `:47, :64, :76, :106, :111`.
  5. Rename `drafts_of_alert()` (`:59-60`) to `stored_drafts()` returning `drafts.list_drafts()` with no filter, and
     update its five call sites (`:74, :88, :101, :107, :114`, inside `test_reminder_is_a_pending_draft`,
     `test_the_same_alert_twice_returns_the_same_draft`, `test_reading_roles_only_are_refused`,
     `test_unknown_alert_is_not_found`, `test_resolved_alert_is_rejected`). Check the exact line numbers in the file;
     they may have moved by a line or two.
  6. Leave every other test (including `test_a_question_calls_no_acting_function` and the AST scan at the end)
     unchanged.
- **Change, `test_briefing_end_to_end.py` (API tail only, `:400-438`):**
  1. Replace `ALERT_IDS = itertools.count(9100)` (`:401`) with `REMINDER_ALERT_ID = 9100`; in `stored_alert`
     (`:404-416`) use it instead of `next(ALERT_IDS)`; call `drafts.reset_memory_store_for_tests()` right after the
     first `get_settings.cache_clear()` and again after `yield`, before the last `get_settings.cache_clear()`.
  2. `:426`: read `drafts.list_drafts()` unfiltered (`[stored] = drafts.list_drafts()`); `:438`: assert
     `drafts.list_drafts() == []`.
  3. Delete `import itertools` (`:7`) only if nothing else in the file uses it (today only `:401` does).
  4. Do not convert this file's other draft reads (the `QUESTIONS` tests' relative `before` compares) and do not
     replace its imports: it is an app test and keeps its current imports.
- **Tests:** `modules/proc_assistant/tests/test_reminder.py` (all), `app/tests/test_briefing_end_to_end.py` (all),
  `app/tests/test_architecture.py` (proves `proc_assistant` tests still import only the `proc_drafts` contract).
  Fail-before evidence: with the reset calls removed and the counters gone, `test_reading_roles_only_are_refused`
  sees the drafts of the tests before it in the same file and fails.
- **Done when:** from `platform/`, `pytest modules/proc_assistant app/tests/test_briefing_end_to_end.py
  app/tests/test_architecture.py -rs` is green, `ruff check` reports no unused import, and `lint-imports` passes.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | No dependency; only `proc_drafts` files |
| 2 | U2 | Needs U1's contract function; touches only the two consumer test files |

## Test strategy

The issue's `## Tests` asks for three things, each mapped to a named test: "creates a draft, resets, and finds no
draft" is G1 `test_reset_empties_the_memory_store`; "refuses to run against the database store" is G2
`test_reset_refuses_on_the_database_store`; "the reminder tests use it instead of their workaround" is G5 (U2).
The `Done when` adds "nothing in production code can call it", which is G4.

Commands, from `platform/` in the venv the dispatcher provides: `lint-imports`, `ruff check .`,
`pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1`. None of the new or changed tests needs PostgreSQL, Redis or AFI's
data, so none may skip. G2 proves "no destructive statement" without a database by showing the SQL store is never
constructed, which is stronger than watching statements: no engine, no connection.

Nothing needs browser or manual QA.

## Edge cases

- Reset on an empty or never-built store: `_memory` is already `None`; the reset is a no-op
  (`test_reset_on_an_empty_store_is_harmless`).
- Reset while the settings cache is stale: the reset reads the cached setting. Consumers clear the cache before
  calling it (U2 step order); a stale `"db"` refuses, which is the safe direction.
- Reset with `DRAFTS_STORE=db`: refused before any SQL import or engine (G2).
- The pending-draft dedupe on `(kind, target)` (`memory.py:18-24`): with a constant alert id, a leftover pending
  draft would be returned instead of a new one. The reset before each test removes that hazard; it is why the
  counters existed.
- Ids restart from 1 after a reset (`memory.py:25`): no consumer asserts a specific id other than the `999` not
  found cases in `app/tests/test_access.py`, which create nothing.
- Audit entries written by drafts live in the separate audit store and are not cleared by this reset; the root
  conftest already resets the audit store before each test (`conftest.py:104-110`).
- A name that only shares the prefix (`..._for_testsuite`) or appears in a string or comment is not flagged by the
  scan (parametrized innocent cases).

## Project rules

- **Numbers from code:** not touched (no deadline, penalty, threshold or score changes).
- **Humans decide:** not weakened. The reset deletes nothing in the database and cannot run there (G2); it never
  validates, signs, sends or notifies. Production code cannot call it (G4).
- **Data protection:** no model call, no data. The refusal message carries no setting value or URL (G3 assertion).
- **Model calls through `inference`:** not touched.
- **No cross-module import outside `contract.py`:** the whole point; the reset is on the contract and
  `proc_assistant` tests import only the contract (`app/tests/test_architecture.py`).
- **Every rule has a unit test:** G1 to G5 each name one.
- **Languages:** the refusal message is French, like every `DraftError`; it is a developer-facing error, not a
  screen string, so no Arabic is needed.
- **Public repository:** the tests use invented targets and field values only.

## Interaction surface

- **Contract additions:** `reset_memory_store_for_tests` and `DraftStoreResetRefused` on
  `modules/proc_drafts/contract.py`. Additive; no existing function or model changes. Callers after this change:
  `modules/proc_drafts/tests/test_reset.py`, `modules/proc_assistant/tests/test_reminder.py`,
  `app/tests/test_briefing_end_to_end.py`.
- **Existing private reset:** `service._reset_memory_store` (`service.py:53`) is unchanged; its callers
  `app/tests/test_api_drafts.py:22,31` and `app/tests/test_api_execution.py:16-21` keep working and are not switched
  (they do not leave drafts behind and may import the service).
- **Routes:** `/drafts/*` (`app/api.py`) and `POST /assistant/briefing` are unchanged; no route exposes the reset.
- **Schema, migrations, tables:** none. The SQL store is not touched.
- **Events and jobs:** none.
- **Screens:** none.
- **Health:** `health()` (`service.py:366`) unchanged.
- **Module boundaries:** `lint-imports` stays green: `proc_drafts` tests import their own module;
  `proc_assistant` tests import `modules.proc_drafts.contract` only.
- **Concurrent work:** the legal-assistant work builds inside `modules/proc_assistant` and may touch
  `modules/proc_assistant/tests/test_reminder.py` or `app/tests/test_briefing_end_to_end.py`. The edits to those
  two files are confined to: `test_reminder.py` lines 3, 22-23, 34-49, 59-60 and the five helper call sites plus
  the `ALERT.id` uses at 64, 76, 106, 111; `test_briefing_end_to_end.py` lines 7, 401-416, 426, 438.

## Risks and open questions

- No `BLOCKING` question. The scope ruling answers the design questions.
- No open blocker issue (the issue lists none; #87 and #50, its related issues, are the work it follows).
- Non-blocking: the scan excludes `conftest.py` files as test code, which the `confirm_rule` scan does not need to
  do. Assumed acceptable because pytest loads `conftest.py` only during tests, and a future autouse drafts reset
  belongs there.
- Non-blocking: the scanner is a copy of the `confirm_rule` one, generalised. A shared helper is a follow-up if a
  third "tests only" name appears.

## Verification

1. From `platform/`: `lint-imports`, `ruff check .`, `AFI_TESTS_FORBID_SKIPS=1 pytest -rs`.
2. Manual check of G5: temporarily delete the two reset calls in `test_reminder.py`'s fixture and run
   `pytest modules/proc_assistant/tests/test_reminder.py`; `test_reading_roles_only_are_refused` must fail. Restore.
3. Regression signal after merge: a production file that imports the reset turns
   `test_reset_is_called_only_from_tests` red; a consumer test that leaks drafts shows up as an unexpected draft in
   an unfiltered `list_drafts()` assertion.

## Out of scope

- A reset for any other store (audit, execution, legal, rule confirmations): ruling item 4.
- A root `conftest.py` autouse drafts reset for the whole suite: not asked; a possible follow-up issue.
- Switching `app/tests/test_api_drafts.py` and `app/tests/test_api_execution.py` from the private reset to the
  contract one: they already reset correctly and are allowed to import the service.
- Moving the AST scanner into a shared kernel test helper.

## Design review

To be filled in after the Codex audit and red team.
