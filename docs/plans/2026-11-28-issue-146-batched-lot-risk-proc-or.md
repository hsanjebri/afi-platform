# One proc_or call for the risk and blocking step of many lots

- **Issue:** #146 (kata `qrcc`)
- **Status:** Draft (audited: SOUND WITH FIXES, fixes applied; awaiting human approval)
- **Kind / product:** features · rassed (labels on the issue: `enhancement`, `rassed`, `wave-3`)
- **Modules touched:** `platform/modules/proc_or`, `platform/modules/proc_assistant` (`tools.py`, its tests,
  one line of its `README.md`), `platform/app/tests/test_briefing_end_to_end.py`
- **Plan item:** none (the issue carries no `Plan item:` line)
- **Base:** `origin/main` at `c8499ac`; branch `issue-146-batched-lot-risk-proc-or`, cut with `--no-track`
- **Date:** 2026-11-28

## Context

The briefing agent's at-risk tool lists, for each at-risk lot, its risk and its blocking step. Today it
gets the risks from one portfolio call, then calls `proc_or.contract.tender_risk(n)` once per distinct
tender among the lines it shows, to read the blocking step. Each of those calls rebuilds a full `proc_or`
context (repository read, observed durations, calendars) and re-simulates every lot of that tender at the
default 10,000 runs. On a large portfolio a briefing is slow, and the work is mostly repeated.

The issue asks for one `proc_or` call that returns, for many lots in one context, the risk and the blocking
step, with exactly the figures the per-tender call gives for the same lot. The scope ruling (last comment on
#146, binding) fixes five points: same figures, proven lot by lot by an equality test that includes lots
whose risk cannot be computed; one context per call, proven by a call-count test in the at-risk tool; a new
function on `modules.proc_or.contract` that `proc_assistant` uses, dropping its per-tender loop and cache;
a bound on lots per call with splitting done by code, tested at the boundary; no change to how risk is
computed.

The blocker #127 is closed (PR #142): a lot without an opening or J120 date now comes back as a `LotRisk`
with `risk=None` and the flags `missing_j120` / `missing_step_dates`, instead of failing the portfolio.

## Current state

Evidence from the worktree of fresh `origin/main` (`c8499ac`). Paths are relative to `platform/`.

**proc_or**

- `modules/proc_or/contract.py:393-395`: `tender_risk(n, settings=None)` delegates to
  `service.tender_risk(n, settings or ORSettings())`.
- `modules/proc_or/service.py:127-137`: `tender_risk` builds `ctx = ctx or build_context(s)`, takes the lots of
  tender `n`, scores them with `_risks` (`:123-124`, one `lot_risk` per lot), and builds `critical_paths` with
  `critical_path(t, ctx.as_of, ctx.settings, ctx.samples, ctx.cal)` for lots whose `status in OPEN_STATUSES`,
  dropping a `None` path (`:132-133`).
- `modules/proc_or/service.py:71-91`: `build_context(s, lots=None, plan=None, as_of=None)` reads
  `contracts.list_tenders()` / `list_plan()` when not given, `as_of = as_of or get_settings().today()`,
  anchors the default board calendar on `last_board_date(lots, as_of)` (`:81`), computes
  `observed_durations(lots, as_of)` over the whole portfolio (`:87`). A lot's figures therefore depend on the
  whole portfolio, `as_of` and the settings, not only on the lot.
- `modules/proc_or/simulate.py:60-62`: `lot_uniforms` seeds each lot with
  `np.random.default_rng([seed, lot.n * 100 + (lot.lot_index or 0)])`: the draws of a lot do not depend on
  which other lots are scored with it, nor on their order.
- `modules/proc_or/risk.py:17-25`: `critical_path` is a median projection (`u = 0.5`) plus a CPM pass, no Monte
  Carlo, no seed; it returns `None` when the lot has no step date (`:22-24`).
- `modules/proc_or/contract.py:88-100`: `CriticalPathResult` carries `remaining_bottleneck_step` (the blocking
  step) and `projected_signature`. `:103-123` `LotRisk` has neither.
- `modules/proc_or/service.py:140-142`: `open_lot_risks` scores open lots in one context, no blocking step, no
  per-lot `try`.
- `modules/proc_or/service.py:145-161`: `lot_risks_for(lot_ids, s, lots, as_of)` is the existing lot-by-lot
  batch (added for the dashboard): one `build_context(s, lots=lots, as_of=as_of)`, per-lot `try`, unknown id
  reported `not_found`, failures logged with lot id and exception class only (`:158`). It returns
  `LotRiskBatch` (`contract.py:154-157`) with no blocking step. Its contract wrapper is `contract.py:408-413`.
- `modules/proc_or/contract.py:29`: `ORSettings.n_runs` defaults to `10_000` (`ge=100, le=200_000`).
- No bound on the number of lots per call exists anywhere in `proc_or`.

**proc_assistant**

- `modules/proc_assistant/tools.py:110-139`: class `_Steps`, a per-invocation cache
  `dict[int, TenderRisk | None]`; `tender(n)` calls `or_contract.tender_risk(n, OR_SETTINGS)` inside a `try`
  (`:115-122`); `step_of(risk)` returns the matching path's `remaining_bottleneck_step`, else
  `risk.current_step or None` (`:124-130`); `projected_of(risk)` returns the path's `projected_signature`
  (`:132-139`).
- `modules/proc_assistant/tools.py:151-175`: `_open_lots()` calls `or_contract.open_lot_risks(OR_SETTINGS)`;
  on any exception it falls back to `contracts.list_tenders()` and one `tender_risk(n)` per open tender.
- `modules/proc_assistant/tools.py:213-246`: `lots_at_risk(language)` sorts the at-risk lots, keeps
  `MAX_LINES = 10` (`:23`), then `steps = _Steps(cache)` (`:221`) and one `tender_risk` per distinct tender of
  the shown lines (`:222`). Lots with `risk is None` are listed first as "non calculable" (`:189-204`).
- `modules/proc_assistant/tools.py:249-280`: `tender_status(tender, language)` makes one `tender_risk` call and
  uses `_Steps({tender: result})` (`:258`) for `step_of` and `projected_of` (`:269`).
- `modules/proc_assistant/tools.py:27`: `OR_SETTINGS: ORSettings | None = None`, passed to every proc_or call.
- `modules/proc_assistant/tools.py:10-22`: cross-module imports are `agent.contract`, `proc_contracts.contract`,
  `proc_or.contract` only. `tools.py` imports none of `numerals`, `lexicon`, `grounding` (the files #147 moves).
- `modules/proc_assistant/README.md:79`: documents the per-tender fallback as a workaround for an upstream
  defect that #127 has since fixed.

**Tests that encode today's behaviour**

- `modules/proc_assistant/tests/test_tools.py:45-76`: `World` fake (`tender`, `portfolio`, `raise_portfolio`,
  `raise_tender`) and the `world` fixture patching `or_contract.open_lot_risks` and `or_contract.tender_risk`.
- `test_tools.py:137` `test_blocking_step_prefers_remaining_bottleneck`, `:203`
  `test_portfolio_failure_falls_back_per_tender`, `:221` `test_missing_json_source_raises_inside_tool_only`,
  `:646` `test_tender_risk_called_once_per_tender` (asserts one `tender_risk` per tender: the behaviour this
  issue replaces). `:248` and `:265` run the real `proc_or` on invented lots.
- `test_tools.py:93, 211, 250, 268, 546, 558, 580, 665`: tests that patch `contracts.list_tenders` themselves.
- `app/tests/test_briefing_end_to_end.py:116-151`: its own `World` and `world` fixture patching
  `open_lot_risks` and `tender_risk` (`:136-137`) and `contracts.list_tenders` to a single lot `901.1` carrying
  invented confidential fields (`:148-150`); `lines_of` (`:160-163`) calls `tools.lots_at_risk`.
- `modules/proc_or/tests/test_contract_lot_risks_for.py`: the pattern for a contract-level batch test
  (`S = ORSettings(n_runs=200)`, invented portfolio from `tests/helpers.py:lot`).

**What does not exist**

- No `proc_or` function returns the blocking step (or the critical path) of many lots from one context.
  `critical_path` is not on the contract; only `TenderRisk.critical_paths` exposes it.
- No bound on lots per call, and no splitting anywhere.
- No call-count test on a batched `proc_or` call; the existing one counts `tender_risk` calls.
- No stub: `grep NotImplementedError` in `proc_or` finds nothing.

## Approach

**New contract function, beside `lot_risks_for`.**

```python
MAX_LOTS_PER_CALL = 200      # contract.py, next to OPEN_STATUSES

class LotRiskStep(BaseModel):
    lot_id: str
    risk: LotRisk
    critical_path: CriticalPathResult | None   # None when the lot is not open or has no step date

class LotRiskStepBatch(BaseModel):
    lots: list[LotRiskStep]          # in the order asked
    failed: list[LotRiskFailure]
    run_info: RunInfo

def lot_risks_and_steps(lot_ids: list[str], settings: ORSettings | None = None,
                        lots: list[TenderLot] | None = None, as_of: date | None = None) -> LotRiskStepBatch
```

`service.lot_risks_and_steps` checks the input first (more than `MAX_LOTS_PER_CALL` ids, or a repeated id:
`ValueError`, before any context is built), then builds **one** context with
`build_context(s, lots=lots, as_of=as_of)`, and for each id in order: unknown id gives
`LotRiskFailure(error="not_found")`; otherwise it computes `lot_risk(t, ctx.as_of, ctx.settings, ctx.samples,
ctx.cal)` and, only when `t.status in OPEN_STATUSES`, `critical_path(t, <same four>)` (else `None`), exactly as
`tender_risk` does at `service.py:130-133`. Both calls sit in one `try`: any exception gives one
`LotRiskFailure(lot_id, type(exc).__name__)` and a log line with the lot id and the class name only, as
`lot_risks_for` does. The full `CriticalPathResult` is returned, not only the step, so the equality with the
per-tender call is checkable on the whole object, and so a later caller needing `projected_signature` does
not need another function.

Why 200: the work of a call grows with lots x runs; at the default 10,000 runs, 200 lots keeps one call to a
bounded, predictable amount of simulation while an ordinary annual portfolio fits in one or two calls. The
value is a single constant; tuning it later changes no test but the boundary ones, which read the constant.

`lot_risks_for`, `tender_risk` and `open_lot_risks` are not changed. `risk.py`, `simulate.py`, `durations.py`
are not touched.

**proc_assistant uses it, and drops `_Steps` and the per-tender fallback.**

- `_open_lots()` reads `portfolio = contracts.list_tenders()` once (a failure propagates, as today), keeps the
  distinct ids of lots with `status in OPEN_STATUSES`, sorts them with `_lot_sort_key`, and splits them into
  consecutive chunks of at most `MAX_LOTS_PER_CALL`. For each chunk it makes one
  `or_contract.lot_risks_and_steps(chunk, OR_SETTINGS, lots=portfolio, as_of=as_of)` call, where `as_of` is
  `None` for the first successful call and that call's `run_info.as_of` for every later one, so all chunks
  share one portfolio and one date. Zero open lots means zero `proc_or` calls.
- A chunk whose call raises: every lot of that chunk is listed "non calculable"; no retry, no per-tender
  call, the next chunk is still asked. A lot in `failed`, or absent from the answer, is listed "non
  calculable". A lot whose `risk.risk is None` (not computable, with its flags) is listed "non calculable", as
  today.
- `_Open` carries the `LotRisk` (or `None`) and the blocking step, computed by one pure helper
  `_blocking_step(risk, path)`: `path.remaining_bottleneck_step` when the path exists and the step is truthy,
  else `risk.current_step or None`. This is `_Steps.step_of` (`tools.py:124-130`) without the cache.
- `lots_at_risk` keeps its sorting, cap, line formats, summary, fact budget and line order unchanged; it only
  takes the step from `_Open` instead of `_Steps`.
- `tender_status` keeps its single `tender_risk` call (it is one tender); `_Steps({tender: result})` is
  replaced by finding the lot's path in `result.critical_paths` and calling `_blocking_step`, with
  `projected_signature` read from the same path. Its output is unchanged.
- `_Steps` and the `open_lot_risks` / per-tender fallback are deleted. `README.md:79` (the fallback sentence)
  is replaced by one sentence saying the at-risk list comes from one `proc_or` call per chunk of
  `MAX_LOTS_PER_CALL` open lots.

Rejected: letting `proc_or` choose the open lots itself (an `open_lot_risk_steps(settings)` with no ids). The
ruling asks for code-side splitting into several calls; with the ids chosen by the caller each call is still
one context and the bound is enforceable at the contract.

### Guarantees, one test each

- **G1 Same figures.** For every lot asked, `lot_risks_and_steps` returns a `LotRisk` equal (model equality)
  to the one in `tender_risk(n).lots` and a `critical_path` equal to the matching entry of
  `tender_risk(n).critical_paths` or `None` when there is none, with an equal `RunInfo`, including expired,
  not-open, missing-J120 and missing-step-date lots:
  `modules/proc_or/tests/test_contract_lot_risks_and_steps.py::test_each_lot_equals_the_per_tender_call`.
- **G2 Same runs.** With `settings=None` both calls run `ORSettings().n_runs` (10,000) with the same seed:
  `test_default_settings_match_the_per_tender_call` (same file).
- **G3 Membership and order do not change a lot's figures** (so splitting cannot change them): a lot asked
  alone, with others, and in reverse order gives equal entries:
  `test_figures_do_not_depend_on_the_other_lots_asked` (same file).
- **G4 One context per call.** One call over lots of several tenders runs `build_context` once and reads the
  repository once: `test_one_context_per_call` (same file).
- **G5 The bound.** `MAX_LOTS_PER_CALL` ids are accepted; `MAX_LOTS_PER_CALL + 1` ids raise `ValueError`
  before any repository read; a repeated id raises `ValueError`:
  `test_bound_is_inclusive_and_checked_before_any_read`, `test_repeated_id_is_refused` (same file).
- **G6 A failing lot does not fail the call**, and its log line holds the lot id and the class name only:
  `test_a_failing_lot_is_reported_not_raised` (same file).
- **G7 One proc_or call for the whole list.** `lots_at_risk` over ten at-risk lots of four tenders makes exactly
  one `lot_risks_and_steps` call holding every open lot id, and no `tender_risk` or `open_lot_risks` call. The
  two legacy functions are replaced by recorders that log every call (any arguments) and never raise, so a
  call swallowed by a `try` in `tools` is still seen; the recorded list must be empty:
  `modules/proc_assistant/tests/test_tools.py::test_at_risk_makes_one_proc_or_call`.
- **G8 Code-side split at the bound.** `MAX_LOTS_PER_CALL` open lots make one call; `MAX_LOTS_PER_CALL + 1` make
  two, of sizes `MAX_LOTS_PER_CALL` and 1, covering every open id once, the second carrying the first's
  `run_info.as_of` and the same `lots` list; zero open lots make no call; in every case exactly one call per
  chunk and no legacy call recorded: `test_tools.py::test_open_lots_are_split_at_the_bound`.
- **G9 A failed chunk is listed, not retried.** A raising call lists its lots "non calculable", is not
  retried, and is not followed by any legacy call (the recorded list stays empty); a lot in `failed` is listed
  "non calculable":
  `test_tools.py::test_failed_call_lists_its_lots_without_retry`.
- **G10 The briefing shows the per-tender figures.** On invented lots with the real `proc_or`, each at-risk line
  equals the line built from `tender_risk(n)` for the same lot (risk display and blocking step):
  `test_tools.py::test_at_risk_lines_equal_the_per_tender_call`.

## Work units

### U1: `lot_risks_and_steps` on the proc_or contract

- **Module:** `platform/modules/proc_or`
- **Depends on:** none
- **Files:** `platform/modules/proc_or/contract.py`, `platform/modules/proc_or/service.py`,
  `platform/modules/proc_or/tests/test_contract_lot_risks_and_steps.py` (new). Exhaustive.
- **Change:**
  - `contract.py`: add `MAX_LOTS_PER_CALL = 200` after `NEEDS_BOARD` (`:20`); add `LotRiskStep` and
    `LotRiskStepBatch` (fields exactly as in Approach) after `LotRiskBatch` (`:154-157`); add the wrapper
    `lot_risks_and_steps(lot_ids, settings=None, lots=None, as_of=None)` after `lot_risks_for` (`:408-413`),
    delegating to `service.lot_risks_and_steps(lot_ids, settings or ORSettings(), lots, as_of)` with the lazy
    `from modules.proc_or import service` import every wrapper uses. Docstring: lots in the given order, one
    context per call, at most `MAX_LOTS_PER_CALL` distinct ids, a lot that fails is reported not raised,
    `lots` is the whole portfolio.
  - `service.py`: add `lot_risks_and_steps(lot_ids, s, lots=None, as_of=None)` after `lot_risks_for`
    (`:145-161`), as described in Approach. Import the two new models and `MAX_LOTS_PER_CALL` in the existing
    `from modules.proc_or.contract import (...)` block (`:14-19`). The `ValueError` messages name the count and
    the bound only, never a lot id. Do not edit `lot_risk`, `critical_path`, `build_context`, `tender_risk`,
    `open_lot_risks`, `lot_risks_for`.
- **Tests** (new file; invented lots from `modules/proc_or/tests/helpers.py:lot`, `AS_OF` from there,
  `S = ORSettings(n_runs=300)`; no AFI data, no marker, no skip):
  - Portfolio fixture with these shapes: tender 1 one open computable lot; tender 2 two lots (`lot_index`
    1 and 2) both open and computable; tender 3 an open lot whose J120 is past (expired, risk 1.0
    « constaté »); tender 4 `published` with no opening (flags `missing_j120`, `missing_step_dates`); tender 5
    open with a J120 but no step date (`missing_step_dates`); tender 6 open with an opening but J120 set to
    `None` (build it with `lot(...).model_copy(update={"j120": None})`; flag `missing_j120`); tender 7 a
    `signed` lot (`not_open`). Pin the date: `monkeypatch.setattr(service, "get_settings", lambda:
    SimpleNamespace(today=lambda: AS_OF))`, and patch `contracts.list_tenders` (the
    `modules.proc_contracts.contract` module) to return the portfolio and `contracts.list_plan` to `[]`.
  - `test_each_lot_equals_the_per_tender_call`: `batch = contract.lot_risks_and_steps(all ids, S)`; for each
    id, `tr = contract.tender_risk(n, S)`; assert `entry.risk == the LotRisk of tr.lots with that lot_id`,
    `entry.critical_path == next((p for p in tr.critical_paths if p.lot_id == id), None)`,
    `batch.run_info == tr.run`, `batch.failed == []`. Also assert the shapes are really exercised: tender 4/5/6
    entries have `risk.risk is None` and the expected flags, tender 3 has `risk.risk == 1.0` and
    `simulated is False`, tender 7 has `"not_open"` in flags and `critical_path is None`, and at least one entry
    has a non-`None` `critical_path.remaining_bottleneck_step`. Then repeat the batch with `lots=portfolio,
    as_of=AS_OF` passed explicitly (the path the briefing uses) and assert it equals the first batch.
  - `test_default_settings_match_the_per_tender_call`: same with `settings=None` on both sides for tenders 1
    and 2 only; assert `batch.run_info.n_runs == tr.run.n_runs == 10_000` and equal seeds, and entry equality.
  - `test_figures_do_not_depend_on_the_other_lots_asked`: ids `["2.1"]`, `["1", "2.1", "2.2"]`,
    `["2.2", "2.1", "1"]` with `lots=portfolio, as_of=AS_OF`: the `2.1` entry is equal in all three; the order
    of `batch.lots` follows the ids asked.
  - `test_one_context_per_call`: wrap `service.build_context` and `contracts.list_tenders` with counters; one
    call over ids of tenders 1, 2, 3 with `lots=None`: each counter is 1.
  - `test_bound_is_inclusive_and_checked_before_any_read`: `MAX_LOTS_PER_CALL` distinct ids (`"1"` plus
    invented unknown ids) with `lots=portfolio` returns, no raise, one entry for `"1"` and the rest in `failed`
    as `not_found`; `MAX_LOTS_PER_CALL + 1` ids with `contracts.list_tenders` patched to raise
    `AssertionError` and `lots=None` raises `ValueError` (so the check ran first).
  - `test_repeated_id_is_refused`: `["1", "1"]` raises `ValueError`.
  - `test_a_failing_lot_is_reported_not_raised`: patch `service.critical_path` to raise
    `ZeroDivisionError("secret detail")` for lot `"2.1"` only; the batch holds the other lots, `failed ==
    [LotRiskFailure(lot_id="2.1", error="ZeroDivisionError")]`, and `caplog` text contains `2.1` and
    `ZeroDivisionError` but not `secret detail`. Also an unknown id gives `not_found`, and `[]` gives an empty
    batch with a `run_info`.
- **Done when:** `cd platform && pytest modules/proc_or -rs` and `lint-imports` are green.

### U2: the at-risk tool makes one proc_or call per chunk

- **Module:** `platform/modules/proc_assistant` (plus one app-level test file)
- **Depends on:** U1 (imports `lot_risks_and_steps`, `LotRiskStep`, `LotRiskStepBatch`, `MAX_LOTS_PER_CALL`)
- **Files:** `platform/modules/proc_assistant/tools.py`, `platform/modules/proc_assistant/tests/test_tools.py`,
  `platform/modules/proc_assistant/README.md` (line 79 only), `platform/app/tests/test_briefing_end_to_end.py`.
  Exhaustive. `README.md` is outside the files the parallel #147 plan was told to expect from this issue: the
  edit is the single line at `:79`, to keep the merge trivial.
- **Change:**
  - `tools.py`: as described in Approach. Delete `_Steps` (`:110-139`) and the fallback in `_open_lots`
    (`:157-175`); `_open_lots()` returns `list[_Open]` where `_Open` holds `lot_id`, `n`, `risk: LotRisk | None`,
    `step: str | None` (drop its `tender_risk` field). Add `_blocking_step(risk, path)`. In `lots_at_risk`,
    build `tail` from the `_Open` entries of the shown lots (keep the sort key, `MAX_LINES`, `_not_listed`,
    `_uncomputed_lines`, the fact budget and the summaries byte for byte). In `tender_status`, replace the
    `_Steps` use as described; keep its single `tender_risk` call and its output. Import the new names from
    `modules.proc_or.contract`; drop imports that become unused. Update the module docstring only if a
    sentence there becomes false. No issue number in code or comments.
  - `README.md:79`: replace the fallback sentence with: « La liste des lots à risque vient d'un seul appel
    `proc_or` (`lot_risks_and_steps`) par tranche de `MAX_LOTS_PER_CALL` lots ouverts : risques et étapes
    bloquantes calculés dans un même contexte, identiques à ceux de `tender_risk`. »
  - `test_tools.py`:
    - `World`: add `batch(lot_ids, settings=None, lots=None, as_of=None)` returning a `LotRiskStepBatch` with,
      for each requested id found in `self.risks`, `LotRiskStep(lot_id, risk, critical_path=path_of(risk,
      remaining, projected))` when the risk's status is open and the id is not in `self.no_path`, else
      `critical_path=None`; ids in `self.fail_lots` go to `failed`; unknown ids to `failed` as `not_found`;
      `self.raise_batch` makes the call raise. Record every call `(list(lot_ids), lots, as_of)` in
      `self.batch_calls`. Return `run_info()` as `run_info`. Remove `portfolio` and `raise_portfolio`; keep
      `tender` and `raise_tender` for `tender_status`.
    - `world` fixture: patch `or_contract.lot_risks_and_steps` with `w.batch`; patch `or_contract.tender_risk`
      with a recorder that appends `("tender_risk", args, kwargs)` to `w.legacy_calls` and then returns
      `w.tender(*args, **kwargs)`; patch `or_contract.open_lot_risks` with a recorder that appends
      `("open_lot_risks", args, kwargs)` to `w.legacy_calls` and returns `([], run_info())`. Neither recorder
      raises on its own (a raise could be swallowed by a `try` in `tools` and hide the call). Patch
      `contracts.list_tenders` with a lazy lambda returning one `TenderLot(id, n, lot_index, status)` per
      entry of `w.risks` at call time. Tests that patch `list_tenders` themselves keep doing so; make each of
      them consistent with the lots its assertions expect.
    - Rewrite `test_blocking_step_prefers_remaining_bottleneck` (`:137`) on the batch fake: path step wins;
      path with `remaining_bottleneck_step=None` gives `current_step`; no path gives `current_step`; neither
      gives « étape non déterminée ». Same expected strings as today.
    - Replace `test_portfolio_failure_falls_back_per_tender` (`:203`) with
      `test_failed_call_lists_its_lots_without_retry` (G9): `raise_batch` lists every open lot non calculable
      with one call made; then `fail_lots` on one lot lists only it non calculable; a `signed` lot is never
      listed and never requested.
    - Keep `test_missing_json_source_raises_inside_tool_only` (`:221`): `list_tenders` raising still raises.
    - Replace `test_tender_risk_called_once_per_tender` (`:646`) with `test_at_risk_makes_one_proc_or_call`
      (G7: ten at-risk lots over four tenders, exactly one `batch_calls` entry whose ids are all ten in
      `_lot_sort_key` order, and `w.legacy_calls == []` after `lots_at_risk`), keeping its `tender_status` part:
      after clearing, `tender_status(tender=1)` leaves exactly one `legacy_calls` entry, `tender_risk` with 1.
    - Add `test_open_lots_are_split_at_the_bound` (G8) using the real `MAX_LOTS_PER_CALL`: open lots with
      risk `0.1` (not at risk, so lines stay small); cases 0, `MAX`, `MAX + 1`. Check call count, chunk sizes,
      that the union of requested ids is every open id once, that the second call's `as_of` is the first
      call's `run_info.as_of` and both calls got the same `lots` object, that `len(batch_calls)` equals the
      number of chunks (0, 1, 2) and `w.legacy_calls == []` in each case, and the summary says
      `sur MAX+1 ouverts`.
    - In `test_failed_call_lists_its_lots_without_retry`, also assert `len(batch_calls) == 1` and
      `w.legacy_calls == []` after the raising call.
    - Add `test_at_risk_lines_equal_the_per_tender_call` (G10): with the real `proc_or`, `invented_lots()`
      (`:232`) plus two open computable lots of one tender, `tools.OR_SETTINGS = ORSettings(n_runs=100)`,
      `tools.AT_RISK_THRESHOLD = 0.0` (every computed lot is shown), `contracts.list_plan` patched to `[]`, the
      date pinned with `monkeypatch.setenv("AS_OF", AS_OF.isoformat())` and `kernel.config.get_settings.
      cache_clear()` before and after (in a fixture). For every computed open lot, rebuild the expected line
      with `tools._risk_line(r, step, "fr")` from `or_contract.tender_risk(n, tools.OR_SETTINGS)` (`r` its
      `LotRisk`, `step` from its `critical_paths` with the same fallback) and assert it is among the tool's
      lines. Do not import `modules.proc_or.service` (import-linter forbids it from `proc_assistant`).
  - `app/tests/test_briefing_end_to_end.py`: in the `World` (`:116-131`) add a `batch` method built like the
    unit fake (paths with `remaining_bottleneck_step="under_evaluation"`, as `tender` builds them today, so the
    asserted lines do not change). In the shared `world` fixture (`:133-151`) patch
    `or_contract.lot_risks_and_steps` with it and **leave `contracts.list_tenders` exactly as today** (the single
    confidential open lot `901.1`), so `open_portfolio` still counts one open lot and
    `test_portfolio_summary_only_answer_is_accepted` (`:287-293`, asserting « 1 lot ouvert » at `:291`) is
    untouched. Add a second fixture, `at_risk_world`, which takes `world` and re-patches
    `contracts.list_tenders` with a lazy lambda returning the confidential `901.1` lot exactly as today plus a
    bare `TenderLot(id, n, status)` for every other entry of `w.risks` at call time. Switch to `at_risk_world`
    only the tests whose assertions need an at-risk line for a lot other than `901.1`: at least
    `test_at_risk_answer_lists_risk_and_blocking_step` (`:209`, asserts the `902` line « risque 81 % » at `:218`)
    and `test_many_non_computable_tenders_fit_the_fact_budget` (`:448`); run the file on the unchanged fixture
    first and switch exactly the tests that fail for that reason, naming them in the report. No test may use
    both an open-lot count and `at_risk_world`; no assertion in the file changes. Keep the `open_lot_risks` and
    `tender_risk` patches only if a test still needs them.
- **Tests:** G7, G8, G9, G10 above, the rewritten `test_blocking_step_prefers_remaining_bottleneck`, and every
  existing test of both files green.
- **Done when:** `cd platform && pytest modules/proc_assistant app/tests/test_briefing_end_to_end.py -rs`,
  `pytest modules/proc_or -rs` and `lint-imports` are green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | The contract the second unit imports |
| 2 | U2 | Needs U1's function and models; shares no file with U1 |

## Test strategy

The spec (this plan and the ruling) sets ten guarantees; each has a named test that fails without the change:
G1-G6 fail because `lot_risks_and_steps` does not exist; G7-G9 fail today because `lots_at_risk` calls
`open_lot_risks` and `tender_risk` and never the new function; G10 passes today and must keep passing, which
is what makes it the end-to-end equality proof after the rewrite. G1 compares whole Pydantic models, so the
risk, the label (« simulé » / « constaté »), the quantiles, the flags and the blocking step are all covered.

Commands, from `platform/`, in the dispatcher's venv, with PostgreSQL and Redis provided: `lint-imports`,
`pytest modules/proc_or modules/proc_assistant app/tests/test_briefing_end_to_end.py -rs`, then the full
`pytest -rs`. No test reads AFI data; none is skipped (CI forbids skips). Nothing needs manual QA: there is
no screen change.

## Edge cases

- Zero open lots: no `proc_or` call, summary unchanged (`0 lot à risque sur 0 ouverts`) (G8).
- Exactly `MAX_LOTS_PER_CALL` and one more (G5, G8).
- A lot not computable for missing dates (risk `None`, flags as reason), expired (`1.0` « constaté »), not open
  (`not_open`, no path) (G1).
- A lot with no step date but a J120: `critical_path` is `None`, the blocking step falls back to
  `current_step` (G1, rewritten blocking-step test).
- A lot whose computation raises: reported in `failed`, listed non calculable (G6, G9).
- The whole call raising (for example the plan file missing while building the context): the chunk's lots are
  listed non calculable, not retried (G9). `list_tenders` itself raising still propagates, as today.
- Repeated ids in the repository: `tools` sends distinct ids; the contract refuses repeats (G5).
- Two chunks across midnight: the second chunk is pinned to the first chunk's `as_of` (G8).

## Project rules

- **Numbers from code.** Risks and blocking steps still come from `lot_risk` and `critical_path`, unchanged;
  `tools` only formats them. No model sees or produces a figure here.
- **Humans decide.** Read-only: no write, no draft, no notification is added.
- **Data protection.** No new model call. The lines given to the agent keep their format, so the confidentiality
  tests of `test_briefing_end_to_end.py` keep holding. Failure logs keep lot id and exception class only (G6).
- **Inference by task name.** Not touched.
- **Contracts only.** `proc_assistant` imports the new names from `modules.proc_or.contract`; the tests import
  no `proc_or` internals. `lint-imports` is part of both units' Done when.
- **Simulated label.** Unchanged: carried by `LotRisk.label` and the summary's simulation note.
- **Citations, languages.** Not touched: French and Arabic lines are built by the same functions.

## Interaction surface

- `lot_risks_for` and its caller `modules/insights/dashboard_context.py:154`: unchanged.
- `tender_risk` callers, unchanged: `app/demo.py:19`, `modules/proc_or/adapters/http.py:15-17` (risk route),
  `modules/proc_legal_assistant/ports.py:46` (and its test `app/tests/test_api_assistant.py:31-37`),
  `proc_assistant/tools.py` `tender_status`.
- `open_lot_risks`: its only caller, `proc_assistant/tools.py:153`, goes away; the function stays on the
  contract (no other caller changes, per the ruling).
- `tools.lots_at_risk(language)`: signature and output shape unchanged; callers
  `modules/proc_assistant/service.py:48` and the registry `modules/proc_assistant/briefing.py:82-85` are not
  edited.
- Parallel #147 edits `proc_assistant/service.py` and moves `numerals.py`, `lexicon.py`, `grounding.py`. This
  plan does not touch those files; `tools.py` imports none of them. The one shared risk is
  `proc_assistant/README.md` (one line here, `:79`).
- Schema, migrations, routes, events, jobs, roles, screens: none (checked: no table, no route and no screen
  reads `_Steps` or the per-tender loop).

## Risks and open questions

- No `BLOCKING` question.
- Non-blocking: the bound value (200). Proceeding on 200; it is a single constant if AFI's portfolio size or a
  timing measurement argues otherwise.
- Non-blocking: in the old code a lot whose risk was known but whose tender's `tender_risk` call raised kept its
  risk with the `current_step` as blocking step; now any exception for a lot makes it "non calculable". This
  only happens on an unexpected exception and errs on the side of not showing an unverified figure.
- Open blocker issues: none (#127 is closed).

## Verification

1. From `platform/`: `lint-imports`; `pytest -rs` (full suite).
2. Real path: start the stack, sign in as the Director General, ask the briefing "Qu'est-ce qui est à risque ?";
   each line's risk and blocking step match `GET /tenders/{n}/risk` for that tender (same `n_runs`, seed and
   date).
3. Regression signal after merge: a briefing line whose risk or blocking step differs from the per-tender risk
   route for the same lot, or a briefing that takes as long as before on a large portfolio.
4. `git diff origin/main --stat` shows no change in `proc_or/risk.py`, `simulate.py`, `durations.py`.

## Out of scope

- Any change to how risk or the critical path is computed, including the seed key `n * 100 + lot_index`.
- Moving the dashboard (`insights`) or `tender_status` onto the new function.
- Removing `open_lot_risks` from the contract.
- A timing benchmark.

## Design review

Filled in by the planner after the Codex audit and red team (`gpt-6.1-sol`, effort `max`), before anything is
built.

- **Audit verdict:** SOUND WITH FIXES (one round; `gpt-6.1-sol`, effort `max`).
- **Red team verdict:** SOUND WITH FIXES (one round; `gpt-6.1-sol`, effort `max`).
- **Raised and fixed:**
  - Both runs: the U2 instruction to make the end-to-end fixture's `list_tenders` return a lot for every
    `World` risk adds a second open lot (`902`), so `open_portfolio` would say « 2 lots ouverts » and break
    `test_portfolio_summary_only_answer_is_accepted` (`app/tests/test_briefing_end_to_end.py:291`, « 1 lot
    ouvert »), while the plan also required every assertion to stay. Fixed per the coordinator's ruling
    (first option): the shared `world` fixture keeps `list_tenders` exactly as today; a separate
    `at_risk_world` fixture adds the other lots, used only by the at-risk tests that need them. No assertion
    in that file changes.
  - Audit: the guard on `open_lot_risks` raised `AssertionError` without recording, and `tools` wraps proc_or
    calls in `try`, so a leftover legacy call could be swallowed and G7 still pass. Fixed per the ruling: both
    `open_lot_risks` and `tender_risk` are replaced in the `world` fixture by recorders that log every call
    (any arguments) and never raise; G7, G8 and G9 assert the recorded list is empty for the at-risk tool, and
    G8 asserts exactly one call to `lot_risks_and_steps` per chunk.
- **Raised and rejected:** none.
- **Could not be checked:** neither run could execute the planned functions or tests (they do not exist
  yet) nor the full `pytest` (its session setup writes synthetic files, outside a read-only review); the
  audit ran `lint-imports --no-cache` on the base and it passed. #147's exact file list could not be checked
  (its plan was not available); the only overlap this plan names is `proc_assistant/README.md:79`.
