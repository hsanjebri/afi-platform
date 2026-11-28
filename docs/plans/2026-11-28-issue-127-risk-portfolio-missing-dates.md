# Risk computation survives lots without an opening or J120 date

- **Issue:** #127 (kata `ahsp`)
- **Status:** Draft
- **Kind / product:** bug · platform (Rassed operations research)
- **Modules touched:** `platform/modules/proc_or`, `platform/app/tests` (one new test file)
- **Plan item:** none (the issue carries no `Plan item:` line)
- **Base:** `origin/main` at `ddbe2c5`; branch `issue-127-risk-portfolio-missing-dates`
- **Date:** 2026-11-28

## Context

`proc_or` computes, per open lot, the probability that the contract is signed after
J120 (offer expiry). The per-lot function assumes every open lot has at least one
step date and a J120. Two lot shapes break that: a lot whose stored status is
`published` but that has no opening date (so no J120), and an open lot with no step
date at all. The first raises `TypeError`, the second `AttributeError`, and because
every portfolio function scores its lots in a bare loop, one such lot makes the
whole call fail: the per-tender risk route answers 500, `open_lot_risks` raises, and
`save_all` raises.

The issue asks that such a lot never makes `open_lot_risks`, `save_all` or the risk
route fail: it is skipped with a stated reason and the other lots are computed. The
same defect class reaches three more portfolio callers found during exploration
(`save_tender`, `what_if`, `schedule`), and this plan covers them because the fix is
a few lines each and leaving them would keep the same 500 one route away.

Open PR #138 (dashboard, issue #74) adds `lot_risks_for` with a per-lot
`try/except` and pre-filters undated lots in `insights`. It does not touch
`risk.py`, `save.py`, `open_lot_risks`, `save_all` or the routes, so it does not fix
this issue. This plan fixes the cause on `main`, independently (see Approach).

## Current state

Evidence from the worktree of fresh `origin/main` (`ddbe2c5`). Paths are relative to
`platform/`.

- `modules/proc_or/risk.py:80-95`, `lot_risk(lot, as_of, s, samples, cal) -> LotRisk`:
  - `:82` `j120 = day_of(lot.j120, as_of)` is `None` when the lot has no J120;
  - `:85-86` returns `flags=["not_open"]` for a status outside `OPEN_STATUSES`;
  - `:87-88` returns `risk=1.0, flags=["expired"]` only when `j120 is not None and j120 < 0`;
  - `:89` `sim = simulate_lot(...)`, which is `None` when the lot has no step date
    (`modules/proc_or/simulate.py:51-54`, `lot_state` returns `None` when no `STEPS`
    field is set, and `simulate_lot` passes that `None` back, `simulate.py:72-74`);
  - `:90` `sig = sim.days["signature_date"]`: **the `AttributeError`** (`sim` is `None`);
  - `:93` `np.mean(sig > j120)` with `j120 = None`: **the `TypeError`**.
- `modules/proc_or/service.py:119-120`, `_risks` is a list comprehension over
  `lot_risk` with no isolation. Its callers: `tender_risk` (`:123-133`),
  `open_lot_risks` (`:136-138`), `what_if` (`:258-283`).
- `modules/proc_or/service.py:291-302`, `save_all` loops open lots, calls `lot_risk`,
  and calls `save_lot` when `r.risk is not None and r.risk >= threshold`. It raises
  today through `lot_risk`.
- `modules/proc_or/service.py:284-288`, `save_tender` calls `save_lot` for every lot
  of tender `n`, without a status filter.
- `modules/proc_or/save.py:220-232`, `save_lot` calls `lot_risk` (`:225`), returns
  `not_open` (`:227-228`) and `expired` (`:229-230`), then `if current.risk < threshold`
  (`:231`): with `current.risk = None` this is a **third `TypeError`**, reachable once
  `lot_risk` stops raising.
- `modules/proc_or/service.py:175-195`, `_schedule` (used by `schedule` `:229` and
  by `what_if` `:272`): for a pool lot (`NEEDS_BOARD`, no board date) with no step
  date, `simulate_lot(...)` returns `None` and `:191` `sim.days["evaluation_report"]`
  raises `AttributeError`; a pool lot with no J120 builds a
  `scheduler.Candidate(..., j120_day=None, ...)` (`:195`) while `scheduler.py:18`
  types it `int` and compares it at `scheduler.py:70` and `:110`
  (`... > c.j120_day`), which raises `TypeError`.
- `modules/proc_or/risk.py:23`: `critical_path` already returns `None` for a lot with
  no step date, and `:73` gives `slack_days=None` when J120 is missing. Not broken.
- `modules/proc_or/backtest.py:63` calls `lot_risk`, and `score` (`backtest.py:28`)
  drops rows whose `predicted_risk is None`, but the same loop first calls
  `outcome_of(by_id[t.id], truth)` (`backtest.py:14-24`), which does
  `lot.j120.date()` at `:18`: a lot with no J120 raises `AttributeError` there even
  after the `lot_risk` guard. `Outcome = Literal["on_time", "expired", "unsuccessful",
  "open"]` (`contract.py:235`).
- `modules/proc_or/contract.py:200-208`, `LotDelta` (what-if rows) has `old_risk`,
  `new_risk`, `delta`, `saved`, `old_simulated`, `new_simulated` and no reason field.
- `modules/proc_or/service.py:67-82`, `build_context` builds the duration samples
  (`observed_durations`, from every lot's populated consecutive steps) and anchors the
  default board calendar on `last_board_date(lots, as_of)` (`:78`) over the whole
  portfolio, whatever each lot's J120. A lot without J120 can therefore still feed
  the samples and the calendar that every other lot is scored with.
- Routes (`modules/proc_or/adapters/http.py`): `GET /tenders/{n}/risk` (`:14-20`)
  calls `tender_risk` and maps only `None` to 404, so any exception is a 500;
  `GET /tenders/{n}/save` (`:45-52`) calls `save_tender`; `GET /or/save` (`:55-58`)
  calls `save_all`. Router mounted at `app/api.py:23`.
- Models (`modules/proc_or/contract.py`): `OPEN_STATUSES` `:17`; `LotRisk` `:102-122`
  (`risk: float | None`, `simulated: bool`, `flags: list[str] = []`); `ScheduleResult`
  `:182-191` (`already_expired: list[str]` is the existing "lots left out, by id"
  pattern); `SaveStatus = Literal["already_safe", "saved", "cannot_save", "expired",
  "not_open"]` `:278`; `SaveResult` `:300-318` (no `flags` field).
- `modules/proc_or/display.py:9-11`: `format_risk(None, ...)` renders `"—"`;
  `result_label(False)` is the "constaté" label used by the existing `not_open` return.
- `service.build_context(s, lots=None, plan=None, as_of=None)` (`service.py:67-70`)
  already accepts in-memory lots, plan and date, so tests need no database.
- Test builder `modules/proc_or/tests/helpers.py:13-19`:
  `lot(n, status, lot_index=None, j120=None, **steps)`; with no `opening` step and no
  `j120` argument the lot has `j120=None`; with no steps at all it has no step date.
  `AS_OF = date(2026, 11, 27)`.

**What does not exist**

- No precondition anywhere in `proc_or` that checks a lot has the dates risk needs;
  "open" is status only.
- No reason field for a skipped lot on `SaveResult`, `ScheduleResult` or `LotDelta`;
  no `missing_*` flag value and no `"unknown"` outcome anywhere.
- No test feeds a lot with `opening=None`/`j120=None` to `lot_risk`,
  `open_lot_risks`, `save_all`, `save_tender`, `what_if`, `schedule` or a route
  (checked `modules/proc_or/tests/*` and `app/tests/test_api.py`, `test_api_or_v2.py`).
- No logging in `proc_or`, and none is added.
- Nothing in `web/` reads `proc_or` flags or `SaveStatus` values (searched `web/lib`,
  `web/components`, `web/app`, `web/messages`; the only `flags: string[]` is
  `web/lib/alerts.ts:47`, which is the alerts API, not `proc_or`).

## Approach

Fix the cause at the one place every risk caller shares, with explicit
preconditions, not a blanket `try/except`.

1. **`lot_risk` checks its inputs before simulating.** After the existing `not_open`
   and `expired` returns, it collects the missing inputs:
   `"missing_j120"` when `lot.j120 is None`, `"missing_step_dates"` when
   `lot_state(lot, as_of) is None`. If any is missing it returns
   `LotRisk(**base, risk=None, simulated=False, label=result_label(False), flags=<those, in that order>)`,
   without calling `simulate_lot`. `current_step`, `elapsed_days` and the signature
   quantiles stay `None`.
2. **`save_lot` reports instead of comparing `None`.** After the `expired` return, if
   `current.risk is None` it returns `SaveResult(**base, status="missing_dates",
   flags=current.flags)`, with no search. `SaveStatus` gains `"missing_dates"`;
   `SaveResult` gains `flags: list[str] = []`.
3. **`save_all` lists the unscored lots.** An open lot whose `lot_risk` has
   `risk is None` is passed to `save_lot` (which now returns `missing_dates`), so the
   decision-maker sees which lots could not be assessed and why. Lots with a risk keep
   today's threshold rule. Docstring updated accordingly.
4. **`_schedule` leaves undated lots out, by id.** A pool lot with `j120 is None` or
   no step date is not made a candidate; its id goes to a new
   `ScheduleResult.missing_dates: list[str] = []`, mirroring `already_expired`.
5. **`what_if` carries the reason.** Its deltas already handle `None` risks
   (`service.py:268-269`) and its expected-expiration sums only add `simulated` risks
   (`:276-277`), which unscored lots are not. `LotDelta` gains
   `flags: list[str] = []`, set to the base-scenario `LotRisk.flags` when that risk
   is `None` (`flags=a.flags if a.risk is None else []`). For an open lot that is
   exactly the missing-input case (`not_open` lots are not in `what_if`, expired lots
   have risk 1.0), so the reason surfaces on every what-if row, including lots that
   are not in the scheduling pool (e.g. `approved_waiting_signature`).
6. **Backtest does not need a J120 to classify the past.** `outcome_of` returns a new
   outcome `"unknown"` with a French basis (`"J120 inconnue : date d'ouverture
   manquante"`) when the lot has no J120, after the `unsuccessful` check (an
   unsuccessful lot needs no J120). `score` already counts only `on_time`/`expired`
   rows, so unknown rows are excluded from the Brier score and the confusion matrix.
7. **The context is unchanged.** Undated lots stay in `build_context`: their
   observed durations and board dates are facts, and dropping them would silently
   change the samples and calendar for every lot. Skipping happens only at scoring.

Rules this plan guarantees, each with a test that fails if broken:

- **R1 (isolation).** A lot missing J120 or every step date never makes
  `lot_risk`, `open_lot_risks`, `tender_risk`, `save_lot`, `save_tender`,
  `save_all`, `what_if` or `schedule` raise, and never makes
  `GET /tenders/{n}/risk`, `GET /tenders/{n}/save` or `GET /or/save` answer other
  than 200.
- **R2 (stated reason).** Such a lot is reported, not dropped: in `open_lot_risks`
  and `tender_risk` with `risk=None`, `simulated=False` and one flag per missing input
  (`missing_j120`, `missing_step_dates`); in `save_lot`/`save_tender`/`save_all` with
  `status="missing_dates"` and the same flags; in `schedule` (and the two what-if
  schedules) by id in `missing_dates`; in every what-if row through `LotDelta.flags`;
  in backtest rows with `outcome="unknown"`, `predicted_risk=None` and the same flags.
- **R3 (skipping is local).** The context (duration samples, default calendars,
  `as_of`) is built from the whole portfolio exactly as today, undated lots included;
  skipping an undated lot changes nothing but that lot's own entry, so each scored
  lot's result equals `lot_risk` run on that same context (same seed, deterministic).
  This plan does **not** promise that a portfolio with the undated lot gives the same
  numbers as one without it: an undated lot can still contribute observed durations
  and the board-calendar anchor, as any lot does today, by design.
- **R4 (facts first).** A lot whose J120 is known and passed stays `expired` with
  risk 1.0 even when it has no step date; a non-open lot stays `not_open`. The missing
  checks run only after those two.
- **R5 (no new failure type).** No `try/except` is added; a lot that fails for any
  other reason still raises, so a real bug is not hidden.

**Rejected:** wrapping `_risks`, `save_all` and `_schedule` in per-lot `try/except`.
It would report an exception class, not a reason, would hide unrelated bugs, and
duplicates the safety net PR #138 already adds for its own caller.

**On PR #138: fix independently on `main`, do not stack.** The defect lives in
`risk.py`, `save.py`, `service.py` and `backtest.py` code that #138 does not change;
stacking would tie a small bug fix to the review of a large feature PR. The edits do
not overlap #138's hunks (it inserts at `contract.py` ~13 and between `RunInfo` and
`TenderRisk` ~136-160 and after `open_lot_risks` ~358; at `service.py` imports, ~25
and after `open_lot_risks` ~140; this plan edits `contract.py` ~182-235 and
~278-318, `service.py` ~175-195, ~265-271 and ~291-302). Once both are merged, `lot_risks_for` returns an
undated lot in `risks` with the reason flags instead of in `failed` as `TypeError`;
`insights` pre-filters undated lots before calling it, so the dashboard is unchanged.

## Work units

### U1: contract additions and the `lot_risk` guard

- **Module:** `platform/modules/proc_or`
- **Depends on:** none
- **Files:** `platform/modules/proc_or/contract.py`, `platform/modules/proc_or/risk.py`,
  `platform/modules/proc_or/tests/test_risk.py`. Exhaustive.
- **Change:**
  - `contract.py`, every model addition of this plan, all with defaults so existing
    callers are unaffected. Touch nothing else in the file (keeps clear of PR #138's
    hunks):
    - `ScheduleResult` (`:182-191`): `missing_dates: list[str] = []` after
      `already_expired`, comment `# lots left out: no J120 or no step date`;
    - `LotDelta` (`:200-208`): `flags: list[str] = []`, comment
      `# why the risk could not be computed (missing_j120, missing_step_dates)`;
    - `Outcome` (`:235`): add `"unknown"`, comment that it means no J120 to judge by;
    - `SaveStatus` (`:278`): add `"missing_dates"`;
    - `SaveResult` (`:300-318`): `flags: list[str] = []`, comment
      `# why the lot was not assessed (missing_j120, missing_step_dates)`.
  - `risk.py` `lot_risk` (`:80-95`): after the `expired` return (`:87-88`) and before
    `simulate_lot` (`:89`), compute
    `missing = (["missing_j120"] if j120 is None else []) + (["missing_step_dates"] if lot_state(lot, as_of) is None else [])`
    (`lot_state` is already imported at `risk.py:10`). If `missing`, return
    `LotRisk(**base, risk=None, simulated=False, label=result_label(False), flags=missing)`.
    No `try/except`, no logging.
- **Tests** (in `test_risk.py`, using `helpers.lot`, `AS_OF`, the module's existing
  `EMPIRICAL` settings and `SAMPLES`; each fails before, passes after unless stated):
  - `test_published_lot_without_opening_or_j120_is_not_scored`: `lot(n, "published",
    tuneps_insertion=-5)` gives `risk is None`, `simulated is False`,
    `flags == ["missing_j120"]`, `risk_display == "—"`, `signature_p50 is None`
    (today: `TypeError`).
  - `test_open_lot_without_any_date_is_not_scored`: `lot(n, "opened")` gives
    `flags == ["missing_j120", "missing_step_dates"]`, `risk is None`
    (today: `AttributeError`).
  - `test_open_lot_with_j120_but_no_step_date_is_not_scored`: `lot(n, "opened",
    j120=30)` gives `flags == ["missing_step_dates"]` (today: `AttributeError`).
  - Boundaries (pass before and after, pinning R4): `lot(n, "opened", j120=-1)` with
    no step date is `risk == 1.0`, `flags == ["expired"]`; `lot(n, "signed")` with no
    date is `flags == ["not_open"]`; a dated lot with `j120=0` (J120 is today) is
    simulated (`simulated is True`, `risk` is a float, no `missing_*` flag).
- **Done when:** `cd platform && pytest modules/proc_or/tests/test_risk.py -rs` and
  `lint-imports` are green.

### U2: portfolio callers report undated lots, and the routes stay 200

- **Module:** `platform/modules/proc_or` (plus one new test in `platform/app/tests`)
- **Depends on:** U1 (the `lot_risk` behaviour and the new model fields)
- **Files:** `platform/modules/proc_or/save.py`, `platform/modules/proc_or/service.py`,
  `platform/modules/proc_or/tests/test_missing_dates.py` (new),
  `platform/app/tests/test_api_risk_missing_dates.py` (new). Exhaustive.
- **Change:**
  - `save.py` `save_lot` (`:220-232`): after the `expired` return and before
    `if current.risk < threshold`, add
    `if current.risk is None: return SaveResult(**base, status="missing_dates", flags=current.flags)`.
  - `service.py` `save_all` (`:291-302`): append `save_lot(...)` when
    `r.risk is None or r.risk >= threshold` (open lots only, as today). Update the
    docstring: every open lot at or above the threshold, plus every open lot whose
    risk could not be computed (status `missing_dates`).
  - `service.py` `_schedule` (`:175-195`): inside the candidate loop (`:183`), after
    the `already` skip, a pool lot with `day_of(t.j120, as_of) is None` is appended to
    a `missing` list and skipped; and where `sim = simulate_lot(...)` is computed
    (`:190`), `if sim is None:` append the id to `missing` and `continue` (reached by a
    lot that has a J120 but no step date). An undated lot cannot be in `already`,
    which needs a J120. Pass `missing_dates=missing` to `ScheduleResult(...)`.
  - `service.py` `what_if` (`:265-271`): pass `flags=a.flags if a.risk is None else []`
    to each `LotDelta`.
  - Do not edit the import block (`service.py:8-20`): PR #138 changes neighbouring
    import lines, and `day_of`/`simulate_lot` are already imported. No change to
    `build_context`, `open_lot_risks`, `tender_risk` or `_risks`. No `try/except`, no
    logging, no route change.
- **Tests** (all in-memory, no database, no AFI data; synthetic lots only, built with
  `helpers.lot` and `service.build_context(ORSettings(), lots=..., plan=[], as_of=AS_OF)`;
  if `lot_weights` needs plan rows for `_schedule`, the implementer uses whatever the
  existing scheduler tests in `test_service.py` pass).
  The portfolio fixture `PORTFOLIO` holds:
  - two dated open lots (one under evaluation, one at commission without board date,
    so `schedule` has candidates);
  - `P1`: a `published` lot with a step date but no opening or J120;
  - `P2`: an `opened` lot with no date at all;
  - `P3`: an `under_evaluation` lot with no date (schedule pool, J120 guard);
  - `P4`: an `under_evaluation` lot with an explicit J120 (`j120=30`) and no step date
    (schedule pool, reaches the `sim is None` guard);
  - `P5`: an `approved_waiting_signature` lot with `board_date` set and no J120 (not in
    the schedule pool; its reason must surface through `what_if`).

  `test_missing_dates.py`:
  - `test_open_lot_risks_reports_undated_lots_and_scores_the_rest` (R1, R2; fails
    before with `TypeError`/`AttributeError`): every open lot appears once; `P1`-`P5`
    have `risk is None` and the expected flags; the dated lots have a float risk.
  - `test_scored_lots_match_direct_computation_on_same_context` (R3): with
    `ctx = build_context(..., lots=PORTFOLIO, ...)`, each dated lot's entry in
    `open_lot_risks(s, ctx)` equals `lot_risk(t, ctx.as_of, ctx.settings, ctx.samples, ctx.cal)`
    (model equality): the skip leaves the shared context and the other lots' results
    untouched. It does not compare against a portfolio without the undated lots (see
    R3).
  - `test_tender_risk_with_an_undated_lot` (R1): a tender whose lots are one dated
    and one undated returns a `TenderRisk` whose `risk` is the dated lot's.
  - `test_save_lot_undated_is_missing_dates` (R2; fails before with `TypeError` at
    `save.py:231`): `status == "missing_dates"`, `flags` carried, `options == []`,
    `evaluated_scenarios == 0`, `current_risk is None`.
  - `test_save_all_lists_undated_lots` (R1, R2): no raise; each undated open lot
    appears with `missing_dates`; a dated lot below the threshold does not appear; one
    at or above does (threshold boundary: use a threshold equal to a dated lot's
    computed risk and assert it is included, `>=`).
  - `test_save_tender_with_an_undated_lot` (R1, R2).
  - `test_schedule_leaves_undated_lots_out_by_id` (R1, R2; fails before): `_schedule`
    over `PORTFOLIO` (call it as the existing scheduler tests do) lists `P3` **and**
    `P4` in `missing_dates`, neither in `assignments`, and still assigns the dated pool
    lot. `P4` is what pins the `sim is None` guard: without it, `P4` raises
    `AttributeError`.
  - `test_what_if_with_undated_lots` (R1, R2): `service.what_if(WhatIfRequest(), lots=PORTFOLIO, plan=[], as_of=AS_OF)`
    does not raise; `P1`-`P5` deltas have `delta is None`, `saved is False` and the
    same `flags` as their `lot_risk` (`P5` gives `["missing_j120"]`); dated lots have
    `flags == []`; both schedules list `P3` and `P4` in `missing_dates`.
  - `test_not_open_and_expired_unchanged` (R4): a `signed` undated lot is not in
    `open_lot_risks`; an expired lot with no step date has `risk == 1.0` and
    `save_lot` returns `expired`.
  - `app/tests/test_api_risk_missing_dates.py` (R1 at the HTTP boundary; fails before
    with 500): use the `signed_in_client(app, monkeypatch, ["procurement_officer"])`
    fixture pattern of `app/tests/test_api.py`, and monkeypatch
    `modules.proc_contracts.contract.list_tenders` (a contract function, so
    `lint-imports` stays green; build `TenderLot` objects from
    `modules.proc_contracts.contract`, never import `modules.proc_or.tests`) to return a
    tender with one dated and one undated lot; `as_of` comes from the test
    environment's `AS_OF=2026-11-27`. Assert `GET /tenders/{n}/risk` is 200 with the
    undated lot's `risk` null and its flags; `GET /tenders/{n}/save` and
    `GET /or/save` are 200 and include the undated lot with status `missing_dates`.
    No exact Monte Carlo values.
- **Done when:** `cd platform && pytest modules/proc_or app/tests/test_api_risk_missing_dates.py app/tests/test_api.py app/tests/test_api_or_v2.py -rs`
  and `lint-imports` are green.

### U3: backtest classifies a lot without J120 as unknown

- **Module:** `platform/modules/proc_or`
- **Depends on:** U1 (the `"unknown"` outcome and the `lot_risk` guard)
- **Files:** `platform/modules/proc_or/backtest.py`,
  `platform/modules/proc_or/tests/test_backtest.py`. Exhaustive.
- **Change:** in `outcome_of` (`backtest.py:14-24`), after the `unsuccessful` return
  and before `j120 = lot.j120.date()`, add
  `if lot.j120 is None: return "unknown", "J120 inconnue : date d'ouverture manquante"`.
  Nothing else: `backtest` already copies `r.flags` into the row and `score` already
  ignores rows that are not `on_time`/`expired`.
- **Tests** (in `test_backtest.py`, with its existing helpers):
  - `test_outcome_unknown_without_j120`: an open lot with no opening and no J120 gives
    `outcome_of(...)[0] == "unknown"`; an `unsuccessful` lot with no J120 still gives
    `"unsuccessful"` (fails before with `AttributeError`).
  - `test_backtest_with_a_lot_without_j120` (R1, R2): `bt.backtest(...)` over lots
    where one open lot has no opening and no J120 (in the snapshot and today) does not
    raise; that row has `predicted_risk is None`, `outcome == "unknown"`,
    `"missing_j120" in flags`; the confusion matrix counts only the other rows
    (sum of its four cells equals the number of `on_time`/`expired` rows).
- **Done when:** `cd platform && pytest modules/proc_or/tests/test_backtest.py -rs`
  is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | No dependency; `contract.py`, `risk.py` and `test_risk.py` only |
| 2 | U2, U3 | Both need U1's fields and guard; U2 owns `save.py`, `service.py` and two new test files, U3 owns `backtest.py` and `test_backtest.py`; no shared file |

## Test strategy

- The spec is the issue's Done when plus rules R1 to R5. Each rule has a named test
  above; the regression tests for the two reported failures are U1's first two tests
  and U2's `test_open_lot_risks_reports_undated_lots_and_scores_the_rest`, all of
  which raise today. The schedule guard has a fixture per path (`P3`: no J120; `P4`:
  J120 but no step date), the what-if reason has `P5` (a lot outside the schedule
  pool), and backtest has its own regression test in U3.
- R3 is tested as stated (same context, same results), not as "a portfolio without
  the undated lot gives the same numbers", which is not promised.
- Boundaries: J120 exactly today (`j120=0`, scored), J120 yesterday (`-1`, expired
  even without step dates), J120 present but no step date, step date present but no
  J120, neither; the `save_all` threshold at equality (`>=`).
- All tests are in memory or on the conftest's synthetic dataset; none needs
  PostgreSQL, Redis or AFI data, so none is skipped (CI forbids skips other than
  `afi_data`, `conftest.py:17`, `.github/workflows/tests.yml:41-43`).
- Existing synthetic-set tests (`test_service.py::test_synthetic_risks`,
  `test_save.py::test_synthetic_save_all`, `app/tests/test_api.py::test_tender_risk`)
  must stay green unchanged: the synthetic set has no undated open lot (otherwise they
  would raise today), so `save_all`'s new branch adds nothing there.
- Commands: from `platform/`, `lint-imports` and `pytest -rs`.

## Edge cases

- An open lot with no date at all gets both flags, in the order `missing_j120`,
  `missing_step_dates`.
- A lot with a J120 set but no opening (possible through an explicit J120) and a later
  step date is scored normally: the check is on the inputs risk actually uses.
- A lot past J120 with no step date: `expired`, risk 1.0 (a fact, not a simulation).
- A non-open lot with no dates: `not_open`, as today.
- A tender whose only lot is undated: `tender_risk` returns `risk=None` (the existing
  `values` filter, `service.py:131-132`), 200 on the route.
- A portfolio where every open lot is undated: `open_lot_risks` returns all of them
  unscored; `save_all` returns all with `missing_dates`; `schedule` has no candidate
  and lists them in `missing_dates` (the solver is called with an empty candidate list;
  U2's implementer confirms `scheduler.solve([], ...)` returns cleanly, and adds the
  case to `test_missing_dates.py` if it does).
- `what_if` expected expirations exclude unscored lots because they are not
  `simulated`; their rows carry the reason in `flags`.
- A lot with no J120 but real step dates still feeds the duration samples and the
  board-calendar anchor (by design, R3); only its own score is skipped.
- Backtest: an unsuccessful lot without J120 stays `unsuccessful`; any other lot
  without J120 is `unknown` and is left out of the Brier score and confusion matrix.

## Project rules

- **Numbers from code.** Unchanged: risk stays a Monte Carlo result computed in code;
  an unscored lot gets no number at all rather than a guessed one.
- **Humans decide.** Not touched: these are read-only computations
  (`adapters/http.py` docstring, BF18); nothing is written, awarded or notified.
- **Data protection.** Not touched: no model call, no logging added; tests use
  synthetic lots only and describe data by shape. No AFI data in tests or the plan.
- **Citations.** Not touched: no legal statement.
- **Languages.** The flags and the `missing_dates` status are machine codes in
  English like the existing `not_open`/`expired`; no screen renders them today
  (checked `web/`), so no French or Arabic string is added. A screen that later shows
  them translates them there.
- **Thin data labelled.** Unscored lots carry `result_label(False)` and `simulated=False`,
  as the existing `not_open` return does; they show `—`, not a percentage.
- **Module boundaries.** Changes stay inside `proc_or`; the API test imports only
  `modules.proc_contracts.contract`. `lint-imports` must stay green.

## Interaction surface

- **`LotRisk` consumers:** `open_lot_risks` (`contract.py:354`), `tender_risk`
  (`contract.py:349`, route `/tenders/{n}/risk`, `app/demo.py:19`), `what_if`
  (`contract.py:364`, `LotDelta` already accepts `None` risks), `backtest`
  (`backtest.py:63`; U3 guards `outcome_of`, `score` skips `None`). New flag values are additive strings.
- **`SaveResult`/`SaveStatus` consumers:** routes `/tenders/{n}/save` and `/or/save`
  (`adapters/http.py:45-58`); tests in `test_save.py` and `app/tests/test_api.py`
  (~77-81). No `web/` consumer. The new field has a default, the new literal is
  additive.
- **`ScheduleResult` consumers:** `schedule` (`contract.py:359`, route `POST /or/schedule`, `adapters/http.py:23`),
  `what_if` (`old_schedule`/`new_schedule`). New field with a default.
- **`LotDelta` consumers:** `what_if` (`contract.py:364`, route `POST /or/what-if`,
  `adapters/http.py:29`). New field with a default.
- **`Outcome`/`BacktestRow` consumers:** `backtest` (`contract.py:341`, route
  `GET /or/backtest`, `adapters/http.py:34`). `"unknown"` is an additive literal;
  `score` already ignores outcomes other than `on_time`/`expired`.
- **PR #138 (open):** compatible, no overlapping hunks (see Approach). After both
  merge, `lot_risks_for` reports undated lots in `risks` with flags rather than in
  `failed`; `insights` pre-filters them, so no visible change.
- **Schema, events, jobs, roles, screens:** none. `proc_or` has no tables
  (`contract.py:15`, results computed on demand), no worker or event calls these
  functions (scout grep of `platform/` found callers only in `proc_or`, its adapters,
  `app/demo.py`, `scripts/or_demo.py` and tests), the routes' roles are unchanged
  (`app/access.py:57`), and no screen calls these routes.

## Risks and open questions

- No `BLOCKING` question.
- Non-blocking: including undated lots in `save_all`'s output widens its meaning from
  "at or above the threshold" to "at or above, or not assessable". Proceeding on that
  because the issue asks for a stated reason and a silent drop would hide exactly the
  lots the Director General cannot see otherwise. If the requester prefers them left
  out of `save_all`, U2 drops the `r.risk is None or` clause and the rest stands.
- Non-blocking: the scope extends past the three callers named in the issue to
  `save_tender`, `what_if`, `schedule` and `backtest`, which fail on the same lots. Each is a
  few lines with its own test; dropping them would leave `/tenders/{n}/save` and
  `POST /or/schedule` answering 500 for the same lot.
- Open blocker issues: none (the issue has no `## Blocked by`). PR #138 is related,
  not a blocker.

## Verification

1. From `platform/`: `lint-imports` and `pytest -rs` (full suite; no new skip).
2. Real path: with the stack up (`docker compose up`) and a tender set containing a
   published lot without opening, `curl` `GET /tenders/{n}/risk`, `GET /or/save` and
   `POST /or/schedule` as a planning role: each answers 200, the undated lot shows
   `risk: null` with `missing_j120`, `missing_dates` status, or its id under
   `missing_dates` respectively. The in-memory API test covers the same path in CI.
3. Regression signal after merge: any 500 from the `proc_or` routes, or a
   `missing_*` flag on a lot that has both a J120 and a step date.

## Out of scope

- `insights` and PR #138's `lot_risks_for`: unchanged; its `try/except` remains a
  safety net for other failures.
- Showing the new reasons on a screen, with French and Arabic text: no screen uses
  these routes yet.
- How a lot comes to be stored as `published` without an opening date (importer or
  status derivation in `proc_contracts`): a data-quality question, worth its own issue
  if the importer can produce it.
- Other `None` paths in the save levers (`save.py:134`, `report_by` on a lot without
  `sent_for_evaluation`): not reached by the lots this issue describes, since `search`
  runs only for scored lots.

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`, audit and red team run in parallel on
commit `c8fb422`.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** SOUND WITH FIXES
- **Raised and fixed:**
  - *R3 was false* (both; major). A lot without J120 can still feed
    `observed_durations` and anchor the default board calendar (`service.py:78`), so
    adding it can change another lot's risk with the same seed; both reviewers
    confirmed it with synthetic probes. Decision: keep the context exactly as today
    (those durations and board dates are facts; excluding them would silently move
    every lot's numbers and need its own explanation) and restate R3 honestly as
    "skipping is local": each scored lot's result equals `lot_risk` on the same
    context. The test is now `test_scored_lots_match_direct_computation_on_same_context`;
    the false "portfolio with vs without" test is removed, and the plan says
    explicitly that such equality is not promised (Approach item 7, Edge cases).
  - *Scheduler `sim is None` guard untested* (audit; major). Every undated fixture lot
    lacked J120, so the first guard hid the second. Added fixture `P4` (J120 set, no
    step date) and the schedule and what-if tests now require it in `missing_dates`.
  - *what-if lost the reason* (red team; major). A lot outside the schedule pool
    (`approved_waiting_signature`, no J120) showed null risks and no reason anywhere.
    `LotDelta` gains `flags`, filled from the base-scenario `LotRisk` when its risk is
    `None` (Approach item 5); fixture `P5` and `test_what_if_with_undated_lots` cover
    it.
  - *Backtest not fixed for free* (both; minor). `outcome_of` dereferences
    `lot.j120.date()` (`backtest.py:18`) before `score` filters. New unit U3 returns
    outcome `"unknown"` for a lot without J120 (Approach item 6), with its own
    regression tests.
  - Consequence for the units: all `contract.py` additions moved into U1 so that U2
    and U3 share no file and run together in wave 2.
- **Raised and rejected:** none.
- **Could not be checked:** nothing reported; both reviewers confirmed the dispatch
  waves' ordering and that the change merges cleanly with PR #138.

### Decision-maker rulings after audit round 2 (final; these win over older text)

- **R2-1 (audit, major): `platform/app/demo.py` is a consumer of `Outcome`.** It indexes `OUTCOME_FR[r.outcome]`, which would raise `KeyError('unknown')`. U3's file list gains `platform/app/demo.py` (add `"unknown"` to `OUTCOME_FR`, French wording "inconnu (J120 manquant)") and one test (in the existing demo/CLI backtest tests, or a new `platform/app/tests/test_demo_backtest_unknown.py`) proving the backtest report prints a row with outcome `unknown` without raising.
- **R2-2 (red team, minor): do not invent the cause.** `j120 is None` does not imply a missing opening date. Wherever U3 states a reason for `unknown`, it says "J120 manquant" (missing J120), never "date d'ouverture manquante".
- **R2-3 (red team, minor): state the backtest guarantee at its real coverage.** The two shapes reported in the issue become `not_launched` in snapshot reconstruction and never reach `outcome_of`'s guard. The guarantee is restated as: "a lot that is still open after snapshot reconstruction and has no J120 gets outcome `unknown` and is left out of the Brier score and the confusion matrix; the backtest never raises for it". U3's regression test builds exactly that shape (an open lot with an opening date and no J120) and also keeps a test that the issue's two shapes go through the backtest without raising.
