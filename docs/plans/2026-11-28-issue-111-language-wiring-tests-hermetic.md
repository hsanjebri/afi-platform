# Language wiring tests: one decision order, and a hermetic subprocess

- **Issue:** #111
- **Status:** Approved (audit round 1 applied)
- **Kind / product:** foundations · platform (bug)
- **Modules touched:** `platform/modules/inference`, `platform/modules/language`
- **Plan item:** none (follow-up to #98, wiring guards into inference)
- **Base:** `origin/main` at `2cc12d5`
- **Date:** 2026-11-28

## Context

`platform/modules/language/tests/test_inference_wiring.py` reports a different `reason` for the same
input from run to run: `timeout` or `unavailable` where `unavailable` is expected, and `unavailable`
where `blocked` is expected. It fails 3 times in 3 on the developer machine and in the local image,
and passes in GitHub CI.

The decision-maker's ruling on the issue sets the target. The reported reason must not depend on
timing or on the machine. The decision order is level gate, outbound scan, egress record, provider,
deadline. A scan finding reports `blocked` before the egress store is touched. A call that would be
sent but whose egress record cannot be written reports `unavailable`. The tests must not depend on a
host port they did not start. A deterministic regression test must fail before the fix.

There are two causes, one in the test and one in the code. The test reaches whatever holds port 5433.
The code lets a failure of the egress store hide a scan finding on a later call in the same process.
Fixing only the test would make it pass while leaving the code defect; fixing only the code would
leave the test machine-dependent. The plan fixes both.

## Root cause, with evidence

The hypothesis in the ruling is **confirmed, and refined**: the dependence on port 5433 is real, but
it is what *exposes* the defect, not the defect itself. The defect is a guards breaker shared between
store-backed and store-free guards operations.

### The chain

1. The subprocess removes `DATABASE_URL` and `REDIS_URL` from its environment
   (`platform/modules/language/tests/test_inference_wiring.py:55`). Settings then fall back to
   `postgresql+psycopg://afi:afi_local@localhost:5433/afi` (`platform/kernel/config.py:158-159`).
   Settings also read the repo-root `.env` (`platform/kernel/config.py:156`), so a developer `.env`
   silently changes the database *and* the provider URLs and keys
   (`platform/kernel/config.py:73,78-80`).
2. Every test script calls `detect` first, a clean text, to `luna.chat`, which is not local
   (`test_inference_wiring.py:37`). A clean external call reaches `record_send`
   (`platform/modules/inference/protection.py:523-538`). That runs `guards.digest` then
   `guards.record`, and both use the guards SQL store (`platform/modules/guards/service.py:110-114`
   and `:181-190`). The store engine uses `get_settings().database_url` when given no URL
   (`platform/modules/guards/store.py:172`).
3. When that database is absent or unmigrated, the store raises `GuardsUnavailable`. `GuardRunner`
   maps that to `guard_unavailable` **and opens its breaker** (`protection.py:192-194`). When the
   connect hangs instead, the wait times out and opens the breaker too (`protection.py:188-191`).
4. The breaker is one per runtime (`platform/modules/inference/runtime.py:91`), and every guards call
   goes through it, including the store-free `redact` and `scan` (`protection.py:340`,
   `:371-372`, preflight `:376-415`, prepare `:471-519`). While it is open, every call fails at once
   with `guard_unavailable` (`protection.py:175-177`).
5. So the next call in the same script, `rewrite_reply` with an amount, never gets its scan. The
   pre-flight fails with `guard_unavailable`, the chain serves nothing, and `_fail` returns
   `NoModelAvailable` rather than `PolicyBlocked`, because no attempt was `scan_refused`
   (`platform/modules/inference/service.py:343-356`). Language maps that to `unavailable`
   (`platform/modules/language/inference_port.py:31-40`). Expected: `blocked`.
6. The `timeout` symptom comes from the same root. On this machine (WSL2, mirrored networking), a TCP
   connect to a closed IPv4 loopback port is not refused: it hangs until the timeout (measured below).
   `record_send` then waits up to `guards_timeout_s = 2.0` (`platform/kernel/config.py:89`), and
   `detect`'s language budget is 3.0 s (`inference_port.py:23`). Process start-up plus a 2 s wait on a
   loaded machine crosses 3 s, and the reason becomes `timeout` (`inference_port.py:56-60`).
7. CI passes because it runs Compose Postgres on 5433 (`.github/workflows/tests.yml:11-15,21-23`),
   and an earlier integration test has migrated it by the time the language tests run (autouse
   `_migrated_database`, `platform/conftest.py:82`). The store works there, the breaker never opens,
   and the external call reaches the provider, which is not configured (`unavailable`).

### Experiments (run by the planner on this machine, worktree at `2cc12d5`)

Each probe ran the test file's own `_run` for `luna.chat` at level `internal`: once with the amount
reply, once with the neutral reply. Each cell is what `detect` and `rewrite` reported.

| Condition on port 5433 | Amount reply | Neutral reply | Runs |
| --- | --- | --- | --- |
| Closed (IPv4 connect hangs ~8 s, IPv6 refuses at once) | detect `unavailable`, rewrite **`unavailable`** | `unavailable` / `unavailable` | 3/3 |
| Throwaway Postgres held on 5433, **unmigrated** | rewrite **`unavailable`** | `unavailable` | 3/3 |
| Throwaway Postgres held on 5433, **migrated** (project image) | rewrite **`blocked`** | `unavailable` | 3/3 |
| `DATABASE_URL` forced to a missing Unix socket (fails at once) | rewrite **`unavailable`** | `unavailable` | 5/5 |
| Same, with `INFERENCE_GUARDS_BREAKER_S=0` | rewrite **`blocked`** | `unavailable` | 3/3 |
| Closed, script runs **only** the amount rewrite (no prior call) | rewrite **`blocked`** | n/a | 3/3 |

`pytest modules/language/tests/test_inference_wiring.py` with 5433 closed: 1 failed,
`test_disabled_model_gives_unavailable_not_exception` with `assert 'timeout' == 'unavailable'` at
line 101 (detect on `luna.chat`), and the external-call tests took 5 to 7 s each.

The last three rows isolate the cause. The same amount reply is `blocked` when it is the first guards
call of the process, or when the breaker cannot open, and `unavailable` when an earlier clean call has
already failed on the store. The "missing Unix socket" row is the deterministic reproduction the
regression tests use: no network, no port, an immediate `GuardsUnavailable`.

The throwaway container was named `issue111-probe-pg5433`, started with `--rm`, and stopped; no other
container was touched.

## Current state

- `platform/modules/inference/protection.py:107-200`: `GuardRunner`, a fixed pool with one breaker. It
  opens on a wait timeout (`:188-191`) and on `guard_unavailable` (`:192-194`); while it is open, every
  call is rejected (`:175-177`).
- `platform/modules/inference/protection.py:340`: `CallProtection` holds one runner, `rt.guard_runner`,
  for everything. `_run` (`:371-372`) is the only way it calls guards.
- Store-free guards calls: `redact` (`guards/service.py:136-139`, `scanner.redact`) and
  `scan_outbound` (`guards/service.py:159-178`, `scanner.scan`, never raises). Both run in the
  pre-flight `work` (`protection.py:402-411`) and the scan in `prepare` (`protection.py:494-501`).
- Store-backed guards calls: `pseudonymise` and `restore` (`guards/service.py:142-156`, via
  `_transform` at `protection.py:443-469` and `restore` at `:542-560`), and `digest` plus `record`
  (`record_send`, `protection.py:523-538`).
- The order *within one model* is already right: `prepare` scans before `record_send`
  (`platform/modules/inference/service.py:225-235`: `_outbound` calls `prepare`, then `record_send`, then the adapter). A finding raises
  `scan_refused` before the egress store is touched (`protection.py:509-513`). What is wrong is the
  shared breaker across calls and lanes.
- `platform/modules/inference/runtime.py:40` declares `guard_runner`; `:91-94` builds it; `:143`
  closes it; `:187` reports its stats under `"guards"`.
- `platform/modules/inference/service.py:343-356`: `_fail` returns `PolicyBlocked` only when every
  non-skipped attempt was `scan_refused`; otherwise `NoModelAvailable`.
- `platform/modules/inference/adapters/base.py:21`: `guard_unavailable` is not retryable, so one
  store failure costs one attempt per model.
- `platform/modules/language/inference_port.py:31-40`: `PolicyBlocked` gives `blocked`, any other
  exception `unavailable`; `:56-60`: a language budget overrun gives `timeout`. The module docstring
  (`:1-7`) states no decision order.
- `platform/modules/language/tests/test_inference_wiring.py:55-62`: the subprocess environment strips
  the two URLs and pins cache (off) and meter (memory), but not the guards store, the provider
  settings, or `.env`. The docstring (`:1-5`) says "No network, no PostgreSQL, no Redis", which is
  false for the external-model paths.
- Language tasks do not pseudonymise (`platform/modules/inference/registry.yaml:39-41`, no
  `pseudonymise` flag), so on their path the scan needs no store at all.

**What does not exist**

- No separation between store-backed and store-free guards calls: one pool, one breaker.
- No statement of the decision order anywhere in inference or language.
- No test where a store failure on one call precedes a scan finding on the next. The nearest are
  `test_record_failure_sends_nothing` (`inference/tests/test_guards_wiring.py:817`) and
  `test_breaker_opens_and_local_still_serves` (`:850`), each with a single kind of call.
- No env or settings switch to give the guards store a memory backend; `store()` always builds
  `SqlStore()` (`guards/service.py:50-65`). `use_store` exists but is not on the guards contract, so a
  language test cannot reach it.
- No test-wide guard against falling back to the default `DATABASE_URL` or `REDIS_URL`.

## Approach

**Rule 1, the decision order (stated in code, tested).** For a call whose chain holds a non-local
model, inference decides in this order, and the first step that decides fixes the reason:

1. level gate: `PolicyBlocked`, language `blocked`;
2. outbound scan of what would be sent: a finding on every external destination is `PolicyBlocked`,
   language `blocked`. **A store failure, on this call or on an earlier one, cannot prevent or
   replace this step**;
3. egress record: when it cannot be written, nothing is sent, `NoModelAvailable`, language
   `unavailable`;
4. provider: not configured, refused or failed is `NoModelAvailable`, language `unavailable`;
5. deadline: `timeout` only when the language budget runs out before inference has decided.

**The fix: two guards lanes, each with its own runner and breaker.** `Runtime` gets a second
`GuardRunner`, `scan_runner`, for the store-free calls (`redact`, `scan`). `guard_runner` stays for
the store-backed calls (`pseudonymise`, `restore`, `digest`, `record`). Both are built from the same
settings (`guards_workers`, `guards_timeout_s`, `guards_breaker_s`); no new setting. A store failure
opens only the store lane's breaker, so a later call is still scanned, and a finding is still
`blocked`. Both lanes still fail closed: a hung or failing scan opens the scan breaker and nothing
external is sent; a hung or failing store opens the store breaker and nothing external is sent.

Separate pools, not just separate breakers: with one shared pool, workers stuck on a hanging store
connect would make the next scan fail as "busy", and the reason would again depend on timing.

**Rule 2, hermetic tests.** The language subprocess pins every outside dependency explicitly, so the
host's ports and `.env` cannot change the outcome:

- `DATABASE_URL` is a PostgreSQL URL whose host is a Unix-socket directory that does not exist.
  libpq fails at once with no network and no port, so the guards store is "forced to fail".
- `REDIS_URL` is a Unix socket path that does not exist.
- `LUNAROUTE_BASE_URL`, `LUNAROUTE_API_KEY` and `OLLAMA_BASE_URL` are set to empty strings. Blank
  means unset (`platform/kernel/config.py:65-66,112`), and an explicit env value beats `.env`.
- `EVENTS_TRANSPORT=memory` and `AUDIT_STORE=memory` are explicit, not inherited from the parent.
- Every libpq variable is dropped: every inherited key starting with `PG` (`PGHOST`, `PGHOSTADDR`,
  `PGPORT`, `PGSERVICE`, `PGPASSFILE`, and the rest). The guards engine passes no host address or port
  (`platform/modules/guards/store.py:167-186`), so an inherited `PGHOSTADDR` could otherwise select
  TCP despite the Unix-socket host.
- Every setting the call path reads is pinned as an explicit environment variable, which beats `.env`.
  The list is enumerated from `kernel.config.InferenceSettings.model_fields`, not written by hand:
  every field annotated `int` or `float` (the `guards_*`, `live_*`, `background_*`, `cache_*` and
  `meter_*` budgets) is pinned to its declared default, except `guards_breaker_s`, which is pinned to
  600. The non-numeric fields on the path are pinned too: `allow_fake`, `registry_file`,
  `cache_enabled`, `meter`, `local_hosts` (empty), and the three provider fields (blank).
- The child prints the effective values it loaded (from `kernel.config.get_settings()`) for every pinned
  field, plus the database URL and whether any `PG*` variable is present. The test asserts that each
  equals its pin. A `.env` that sets a budget, a provider or a URL therefore fails the test instead of
  changing an outcome. No kernel change.

The rejected alternative is a memory backend for the guards store selected by an env switch. It would
add a production setting that can silently drop the egress log, which #6 requires to fail closed. The
ruling allows "an explicitly unreachable address", and that is what keeps production unchanged.

The cost of this choice: with the store forced to fail, the language file no longer reaches the
"provider not configured" branch for `luna.chat`, because the call stops one step earlier, at the
egress record. Both give `unavailable`. The provider branch stays covered in-process by
`inference/tests/test_guards_wiring.py` (`MemoryGuards` with a working record).

**Pseudonymising tasks.** For a task that pseudonymises, the text to scan does not exist until the
pseudonym store answers (`protection.py:443-469`). A store failure there is `unavailable`, fail closed,
even if the text would also have had a finding. Language tasks do not pseudonymise, so the issue's
cases are unaffected. This is stated in the docstring, not changed.

## Work units

### U1: inference, separate the store-free guards lane and state the decision order

- **Module:** `platform/modules/inference`
- **Depends on:** none
- **Files:** `platform/modules/inference/protection.py`, `platform/modules/inference/runtime.py`,
  `platform/modules/inference/tests/test_guards_wiring.py`,
  `platform/modules/inference/tests/test_protection.py`,
  `platform/modules/inference/tests/test_runtime.py`. Exhaustive.
- **Change:**
  1. `runtime.py`: add the field `scan_runner: GuardRunner` to `Runtime`, right after `guard_runner`
     (`:40`). In `build_runtime` (`:91-94`), build a second
     `GuardRunner(inf.guards_workers, inf.guards_timeout_s, inf.guards_breaker_s, clock)` and pass it.
     In shutdown (`:142-145`), close `scan_runner` as well, each in its own `try`. In `describe`
     (`:187`), keep `"guards": rt.guard_runner.stats()` and add `"guards_scan": rt.scan_runner.stats()`.
  2. `protection.py`, `CallProtection.__init__` (`:340`): also keep `self._scan_runner = rt.scan_runner`.
     Give `_run` (`:371-372`) a keyword `runner: GuardRunner | None = None` (default the store runner).
     The pre-flight `work` (`:402-411`, redact and scan) and the scan `work` in `prepare` (`:494-501`)
     run on `self._scan_runner`. `_transform` (pseudonymise), `record_send` (digest and record) and
     `restore` stay on `self._runner`.
  3. `protection.py`, module docstring (`:1-13`): add a short "Decision order" paragraph with the five
     steps of Rule 1. Add the two lanes: store-free calls (redact, scan) and store-backed calls
     (pseudonymise, restore, digest, record) run on separate runners with separate breakers, so a store
     failure never prevents the scan of a later call. Add the pseudonymising-task sentence from the
     Approach. Update the `GuardRunner` sentence (`:10-11`) to say "one `GuardRunner` per lane". No
     issue numbers in code or comments.
  4. `tests/test_guards_wiring.py`: `World.set_runner` (`:135-137`) gains `lane: str = "both"`
     (`"store"`, `"scan"` or `"both"`). For each lane it replaces, it first **closes the runner being
     replaced**, then installs a fresh `GuardRunner` with the given parameters, so no pool is left
     alive. `World.block_worker` (`:139-155`) gains `lane: str = "scan"` and blocks the only worker of
     that lane's runner. Then go through every use of `set_runner`, `block_worker`,
     `rt.guard_runner.run` and `rt.guard_runner.breaker_open()` in the file (at least `:628-660`,
     `:850-870`, and the F1 `induce` helper at `:920-945` with its tests). Point each one at the lane the
     behaviour under test uses: pre-flight and scan causes (redaction hang, busy pre-flight, the
     "breaker" cause of F1) on `rt.scan_runner`; record, digest, pseudonymise and restore causes on
     `rt.guard_runner`. Do not delete a test. One assertion changes meaning on purpose, as follows.
  4a. `test_breaker_opens_and_local_still_serves` (`:850-868`). Today `:863` asserts that *every*
     guards counter is unchanged after the store breaker opens; after the split, the second call is
     scanned again. Replace `:863` with two explicit assertions against the snapshot `before`:
     - the store-lane counters are unchanged: `digest`, `record`, `pseudonymise`, `restore`;
     - the scan lane ran again: `redact` and `scan` are each strictly greater.
     The counter names are those of `tests/guards_double.py:77-135`. Keep `:864`. At `:868`, take a new
     snapshot after the second call and assert the local-only call leaves *all* counters equal to
     it: a local chain never calls guards on either lane. Add `rt.scan_runner.breaker_open() is False`
     after `:857`.
  5. `tests/test_protection.py` (`Env`, `:60-71`, `close` at `:83-86`). `build_runtime` at `:66`
     already built both runners, so **close `self.rt.guard_runner` and `self.rt.scan_runner` before
     replacing them** (today `:66-71` leaks the original pool). Then install `self.runner` as
     `rt.guard_runner` and a separate `self.scan_runner = GuardRunner(workers, timeout_s, breaker_s)` as
     `rt.scan_runner`. `Env.close` closes both. Fix any test in the file that asserts on the scan lane
     through `self.runner`.
  6. `tests/test_runtime.py` (`:127-163`): assert that `rt.scan_runner` is a `GuardRunner` distinct
     from `rt.guard_runner`, that `describe()` reports `"guards_scan"` without text, and that shutdown
     closes both.
- **Tests** (new, in `tests/test_guards_wiring.py`, using the `world` fixture, `MemoryGuards`, the
  `proc.only_luna` task and `AMOUNT_FORMS` or `CIN_FORMS` texts as the existing tests do):
  - `test_store_failure_does_not_hide_a_later_scan_finding`: `guards.fail_record = True`. First a
    clean external call raises `NoModelAvailable`, sends nothing (`luna.request_count() == 0`), and
    leaves `rt.guard_runner.breaker_open()` true. Then, in the same runtime, a call whose text holds an
    amount raises `PolicyBlocked`; `guards.calls["record"] == 1` (only the first call's) and
    `luna.request_count() == 0`. **Fails before:** the second call raises `NoModelAvailable`.
  - `test_scan_finding_is_blocked_before_the_egress_store`: `guards.fail_record = True` from the
    start; an amount call raises `PolicyBlocked` and `guards.calls.get("record", 0) == 0`. This pins
    step 2 before step 3; it may already pass, and says so in its docstring.
  - `test_store_breaker_leaves_the_scan_lane_closed`: after the first call of the first test,
    `rt.scan_runner.breaker_open()` is false.
  - `test_scan_hang_opens_only_the_scan_breaker_and_sends_nothing`: `set_runner(rt, lane="scan",
    timeout_s=0.3)`, `guards.hang_scan_s = 5`; a clean external call raises `NoModelAvailable` within
    `BOUND`, sends nothing, `rt.scan_runner.breaker_open()` is true, `rt.guard_runner.breaker_open()`
    is false. This is the fail-closed direction of the new lane.
  - In `tests/test_protection.py`, `test_env_teardown_leaves_no_guards_threads`. Snapshot the alive
    threads whose name starts with `inference-guards-` (`protection.py:130`). Build an `Env`, run one
    job on each lane, and call `close()`. Join every thread that was not in the snapshot, with a 2 s
    timeout each, then assert none is alive. **Fails before:** the runner built at `:66` is never
    closed.
- **Done when:** `cd platform && lint-imports && pytest modules/inference -rs` is green, and
  `pytest modules/inference/tests/test_guards_wiring.py -k "later_scan_finding"` fails on `2cc12d5`
  (checked with `git stash` of the non-test changes, or by reasoning recorded in the report if stash
  is impractical).

### U2: language, hermetic subprocess, regression test, and the stated mapping

- **Module:** `platform/modules/language`
- **Depends on:** U1 (the regression test expects `blocked` after a store failure, which needs the
  separate scan lane)
- **Files:** `platform/modules/language/tests/test_inference_wiring.py`,
  `platform/modules/language/inference_port.py` (docstring only). Exhaustive.
- **Change:**
  1. `test_inference_wiring.py`: add module constants `UNREACHABLE_DATABASE_URL =
     "postgresql+psycopg://afi@/afi?host=/nonexistent-afi-test/no-postgres"` and
     `UNREACHABLE_REDIS_URL = "unix:///nonexistent-afi-test/no-redis.sock"`.
     In `_run` (`:52-69`), drop these from the copied environment: `DATABASE_URL`, `REDIS_URL`,
     `RASSED_DATABASE_URL`, `RASSED_REDIS_URL`; every key starting with `INFERENCE_`, `LUNAROUTE_` or
     `OLLAMA_`; and **every key starting with `PG`**, which covers every libpq variable.
     Then set:
     - `DATABASE_URL` and `REDIS_URL` to the constants;
     - `LUNAROUTE_BASE_URL`, `LUNAROUTE_API_KEY` and `OLLAMA_BASE_URL` to `""`;
     - `EVENTS_TRANSPORT=memory` and `AUDIT_STORE=memory`;
     - the four existing `INFERENCE_*` pins (`:57-61`), plus `INFERENCE_LOCAL_HOSTS=""`;
     - **the budget pins**. A module-level helper `_budget_pins()` builds them from
       `kernel.config.InferenceSettings.model_fields`: every field whose annotation is `int` or `float`
       becomes `INFERENCE_<NAME>` set to `str(field.default)`, except `guards_breaker_s`, which is
       `"600"` so the store breaker cannot close between two calls of one script on a slow machine. It
       is enumerated, not a hand list, so a budget added later is pinned automatically. A unit test,
       `test_budget_pins_cover_every_numeric_inference_setting`, asserts that the pins include every
       `live_*`, `background_*` and `guards_*` field and that each value parses back to the default
       (600 for the breaker).

     Give `_run` an optional `script` parameter, defaulting to `_SCRIPT`.
  2. Every script ends by printing an `"effective"` object, computed in the child from
     `kernel.config.get_settings()`:
     - `database_url`, `redis_url`;
     - for every pinned inference field, the value loaded;
     - `lunaroute_base_url`, `ollama_base_url`, and whether `lunaroute_api_key` is None;
     - `pg_env`: the sorted list of environment keys starting with `PG`.

     The pinned field names reach the child in the script prefix, the way `LEVEL` and `REPLY` do.
     `_run` asserts on every run that:
     - every effective value equals its pin (numbers compared after `float()`);
     - the URLs equal the constants;
     - the provider fields are None;
     - `pg_env == []`.

     `kernel` is shared infrastructure, so language may import it. This is the hermeticity test: it
     fails if a later edit drops a pin, or if `.env` or an inherited variable wins.
  3. Rewrite the module docstring (`:1-5`) to say what is true: no network, no PostgreSQL, no Redis,
     because the subprocess pins both URLs to addresses that fail at once without a network, blanks
     the provider settings, and asserts the pins took effect.
  4. `test_disabled_model_gives_unavailable_not_exception` (`:93-102`): keep the `fake.off` half
     unchanged. In the `luna.chat` half, replace the comment with "an external model whose egress
     entry cannot be written fails the same way: flagged, never raised". Also assert
     `out["refine"]["status"] == "unavailable"`.
  5. `test_amount_bound_for_an_external_model_is_blocked_before_the_provider` (`:105-109`): keep
     the assertion; extend the comment to say the clean `detect` before it has already failed on the
     egress store in the same process.
  6. New `test_egress_store_failure_keeps_the_decision_order`: a dedicated script, run once, in this
     order in one process with the store forced to fail: `detect` on a clean text, `rewrite_reply` of
     `NEUTRAL_REPLY`, `rewrite_reply` of `AMOUNT_REPLY`, `rewrite_reply` of `NEUTRAL_REPLY` again, all
     at level `internal` on `luna.chat`. Assert: `unavailable`, `unavailable`, `blocked`,
     `unavailable`, with `original_kept` true each time. **Fails before U1:** the third is
     `unavailable` (reproduced 5 times in 5 by the planner with this exact store configuration).
  7. `inference_port.py`, module docstring (`:1-7`): add the mapping in decision order. Inference
     decides gate, then scan, then egress record, then provider; `PolicyBlocked` (gate or scan finding)
     is `blocked`; any other inference failure (egress record not written, provider unavailable) is
     `unavailable`; `timeout` only when this module's budget runs out before inference answers; `busy`
     when no slot is free. No code change in this file.
- **Tests:** the new test above, `test_budget_pins_cover_every_numeric_inference_setting`, and the
  `effective` assertions in every existing test of the file.
- **Done when:** `cd platform && lint-imports && pytest modules/language -rs` is green, and the file
  passes 20 consecutive runs (see Verification).

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | No dependency |
| 2 | U2 | Its regression test needs U1's scan lane; no file shared with U1 |

## Test strategy

- The spec is Rule 1 and Rule 2. The in-process inference tests pin Rule 1 with `MemoryGuards`, with
  no timing, no thread race and no I/O. The language test pins the same rule end to end through the
  real guards contract, with a store that fails at once. A missing Unix-socket directory makes libpq
  fail before any network, so neither depends on a clock or a port.
- Both new regression tests fail on `2cc12d5`: the inference one by construction (the shared
  breaker), the language one as measured (5/5).
- The pre-existing assertions in the language file stay, so behaviour already promised does not
  silently change. The one meaning that moves, the `luna.chat` half of the disabled-model test
  (provider branch to egress branch), is called out in the Approach.
- No test needs AFI's data. None needs PostgreSQL or Redis. The DB-gated inference SQL tests
  (`test_guards_wiring_sql.py`) are untouched and keep running in CI.

## Edge cases

- A clean call first, then a finding: the core case, covered in both units.
- A finding first, then a clean call: the store is never touched by the first call, and the second
  is `unavailable`. Covered by the language test (third, then fourth call).
- The scan itself hangs: the scan breaker opens and nothing external is sent (fail closed). Covered
  by `test_scan_hang_opens_only_the_scan_breaker_and_sends_nothing`.
- Both lanes saturated: each lane has `guards_workers` workers, so the thread count per runtime
  doubles (default 4 to 8 daemon threads). Busy on the scan lane stays `guard_unavailable` and fails
  closed.
- A chain with a local fallback: unchanged. A local destination never goes through guards
  (`protection.py:364-365`), and `test_breaker_opens_and_local_still_serves` keeps passing.
- A pseudonymising task with the store down: `unavailable`, by design (see Approach).
- The breaker closing mid-script on a very slow machine: prevented in the language test by
  `INFERENCE_GUARDS_BREAKER_S=600`. In-process tests use the runtime clock.
- A developer `.env` that sets the database, a provider key or any inference budget: overridden by
  explicit env values, and detected by the `effective` assertions.
- An inherited libpq variable (`PGHOSTADDR`, `PGPORT`, `PGSERVICE`...): dropped, and detected by the
  `pg_env == []` assertion.
- A test that replaces a guards runner: closes the one it replaces, on both lanes, and
  `test_env_teardown_leaves_no_guards_threads` catches a leak.

## Project rules

- **Numbers from code.** Not touched: no deadline, penalty, threshold or score changes.
- **Humans decide.** Not touched.
- **Data protection.** Strengthened. Nothing external is sent without its egress entry: unchanged and
  still tested (`test_record_failure_sends_nothing`). A scan finding is now refused even when the
  store is down, instead of being reported as an availability problem. No text is logged; the new
  tests print statuses and booleans only. The language test can no longer reach a configured provider
  through a developer `.env`.
- **Every model call goes through `inference` by task name.** Unchanged.
- **No cross-module import outside `contract.py`.** U1 stays inside inference. U2's test imports only
  `modules.language.contract` and, in the child script, `kernel.config` (shared infrastructure, not a
  module). `lint-imports` is in both units' Done when.
- **Citations, languages.** Not touched: no legal text, no user-facing text.

## Interaction surface

- `Runtime` gains a required field `scan_runner`. `Runtime` is built only by `build_runtime`
  (`runtime.py:91-94`). Checked with grep: the only other code that reads or writes `guard_runner` is
  `runtime.py:143,187`, `protection.py:340`, and the tests `test_guards_wiring.py:136-152,857,936-937`,
  `test_protection.py:70` and `test_runtime.py:127-163`. All of them are in U1's file list.
- `describe()` output gains `"guards_scan"`; the existing key `"guards"` is unchanged, so no reader of
  the inference status breaks. It is additive and carries counters only.
- Language status strings and the language contract: unchanged. The callers `rewrite.py`,
  `detection.py` and `arabizi.py` map statuses as before (`inference_port.py` callers at
  `detection.py:195`, `arabizi.py:162`, `rewrite.py:109`).
- Guards contract: unchanged. No schema, migration, route, event, role or screen is touched.

## Other tests with a hidden default-URL fallback (ruling, item 2)

Searched all tests under `platform/`. Findings:

- **In scope, fixed by U2:** `platform/modules/language/tests/test_inference_wiring.py:55`, the only
  test that runs code reaching the guards store without pinning `DATABASE_URL`.
- **Guards and inference tests: none.** Guards tests use `MemoryStore` or `use_store`
  (`guards/tests/test_service.py`, `test_pseudonyms.py`, `test_leaks.py`), or `temporary_database()`
  behind a `db_available()` gate (`test_store.py`, `test_guards_sql.py`). Inference tests inject
  `MemoryGuards`, or pass an explicit `DATABASE_URL` to children (`test_guards_wiring_sql.py:116`).
  `test_runtime.py` builds a SQL meter sink that never connects.
- **Outside these modules, to record on the issue:** no test depends on the default URL for its
  outcome. `app/tests/test_retrieval_through_inference.py` uses `temporary_database()` behind a skip
  gate; `modules/retrieval/tests/test_service.py:575` monkeypatches `get_engine`; app event tests set
  `REDIS_URL` explicitly (`app/tests/test_worker_events.py:95,117`, `test_entry_point_events.py`,
  `test_bus.py`). One pattern is worth recording, though it is not a dependence: the collection-time
  `skipif(not db_available())` gates in many integration files probe the default URL when
  `DATABASE_URL` is unset. On a host that drops loopback connects rather than refusing them, each
  probe waits its 3 s connect timeout, so local collection gets slow. It does not change any outcome.

## Risks and open questions

- No `BLOCKING` question.
- Non-blocking: with a store that *hangs* rather than fails, in production, `detect` can still report
  `timeout`. The guards wait (up to 2.0 s) plus everything else can exceed its 3.0 s budget. That is a
  true deadline, step 5, reached because steps 3 and 4 had not decided in time; it no longer hides a
  scan finding, which is the defect. Shortening `guards_timeout_s` or passing the language budget down
  to inference is a tuning question for a follow-up, not this fix. Assumption if unanswered: leave the
  budgets as they are.
- Non-blocking: doubling the guards workers per runtime (two lanes) is accepted; the pools are small
  daemon pools and `guards_workers` still bounds each.
- Open blocker issues: none (the issue lists no blockers).

## Verification

1. From `platform/`: `lint-imports`, then `pytest modules/inference modules/guards modules/language -rs`,
   then the full `pytest -rs`.
2. Twenty consecutive runs of the language file, **with port 5433 closed**, in a subshell that exits
   non-zero on the first failure:
   `( for i in $(seq 20); do pytest -p no:cacheprovider modules/language/tests/test_inference_wiring.py -q || exit 1; done )`.
   (`|| break` would hide a failure, since `break` returns success.)
3. The same twenty, **with 5433 held** by a throwaway PostgreSQL started for the purpose (unique
   container name, `--rm`, stopped afterwards; for example the project `afi-postgres:dev` image with
   user `afi`, password `afi_local`, database `afi`, on `-p 5433:5432`), both unmigrated and migrated.
   The results must be identical to step 2, which proves the file no longer reads 5433.
4. CI on the pull request is green.
5. After merge, a regression looks like any language status in this file other than the asserted one,
   or an `effective` assertion failure.

## Out of scope

- A memory backend for the guards store behind a setting (rejected above).
- Tuning `guards_timeout_s` or language budgets, or passing a deadline from language to inference
  (open question above).
- Making collection-time `db_available()` probes faster on hosts that drop loopback connects
  (recorded above, outside the three modules).
- Pseudonymising tasks with the store down (fail closed as today, documented).

## Design review

Round 1 on Codex (`gpt-6.1-sol`, effort `max`), both runs read-only on plan commit b3772ff. Both runs
confirmed that the runner split keeps every external send fail-closed: scan, then egress record, then
send. The decision-maker ruled on the findings ("Ruling after audit round 1" on the issue); no round 2.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** SOUND WITH FIXES
- **Raised and fixed:**
  - *`.env` still controls timing* (audit and red team, major). Stripping `INFERENCE_*` from the
    inherited environment does not stop `.env` from setting `INFERENCE_GUARDS_TIMEOUT_S` or the
    `INFERENCE_LIVE_*` budgets (`kernel/config.py:73`). The red team showed tiny live budgets turning a
    fake-provider `rejected` into `unavailable`, with the old `pinned` check still true. Now (ruling 1)
    every numeric inference setting is pinned as an explicit env variable, enumerated from
    `InferenceSettings.model_fields`, with the breaker at 600. The child prints the effective values,
    and the test asserts each equals its pin. A unit test checks that the enumeration covers every
    `live_*`, `background_*` and `guards_*` field. No kernel change. (Rule 2, U2.1-2.)
  - *libpq variables leak* (red team, major). An inherited `PGHOSTADDR` or `PGPORT` survives the scrub,
    and the guards engine does not override them (`guards/store.py:167-186`), so the "missing socket"
    URL is not guaranteed to stay off the network. Now (ruling 2) every `PG*` key is dropped, and the
    child reports `pg_env`, asserted empty. (Rule 2, U2.1-2.)
  - *An assertion contradicts the split* (audit, major). `test_guards_wiring.py:863` asserts every
    guards counter is unchanged after the store breaker opens, but the fix makes the next call scan
    again. The plan's "keep every assertion's meaning" was wrong here. Now (ruling 3) U1.4a replaces it
    with two explicit assertions: the store-lane counters are unchanged, and the scan-lane counters
    grew. `:868` is re-snapshotted after the second call, so the local-only call touches neither lane.
  - *Fixture replacement leaks a pool* (audit, major). `test_protection.py:66` builds a runtime, then
    replaces its runner without closing it, and the plan would have leaked the new scan runner the
    same way. Now (ruling 4) U1.4 and U1.5 close every replaced runner on both lanes, and
    `test_env_teardown_leaves_no_guards_threads` asserts no guards thread survives `Env.close()`.
  - *The repeat loop masks failure* (audit, minor). `|| break` exits 0. Now (ruling 5) the loop runs in
    a subshell with `|| exit 1`. (Verification, step 2.)
- **Raised and rejected:** none.
- **Could not be checked:** both runs noted that the post-implementation tests, the repetition matrix
  with 5433 closed and held, and CI cannot be verified before the build. They remain the Done-when of
  U1 and U2 and of the Verification section. The audit confirmed `lint-imports` passes on the base
  (three contracts, cache disabled).

