# Rassed: show each lot's blocking step in the dashboard watchlist

- **Issue:** #167 (kata `3fzp`)
- **Status:** Approved (Codex round 1 rulings applied)
- **Kind / product:** features · rassed
- **Modules touched:** `platform/modules/proc_or` (contract, batch service), `platform/modules/proc_assistant`
  (one line), `platform/modules/insights`, `platform/app/tests`, `web/`
- **Plan item:** none in `docs/PLAN.md`; follow-up of #146 (merged as #164) and of the closed #150
- **Base:** `origin/main` at `2ee4e9e` (merge of #164)
- **Branch / worktree:** `issue-167-watchlist-blocking-step`, `../AFI-wt/issue-167-watchlist-blocking-step`
- **Date:** 2026-11-28

## Context

The Rassed dashboard watchlist already shows, for each dated lot, the days left before J120 and the
simulated offer-expiry risk. It does not say *why* a lot is late: which procurement step blocks it. The
briefing agent already says it ("étape bloquante"), from the batch call that #164 added to `proc_or` (risk
and critical path of many lots in one call). The issue asks the watchlist to show the same fact next to the
risk and, for a lot whose offers have expired, a line that says so instead. Per the ruling posted on the
issue, the label is the briefing's: "Étape bloquante : <étape>" in French, "المرحلة المعرقلة : <المرحلة>" in
Arabic (right to left).

The figure is computed by code (`proc_or`), never by a model. Access does not change: only risk readers
(`RISK_READERS`, equal to `PLANNING`) see it; a restricted reader sees nothing of it.

Done when (issue, binding): the watchlist shows the blocking step for every open lot with a computed risk,
in French and Arabic, with a unit test for the label mapping and for the restricted case.

## Current state

Data path, web to back end:

- `web/app/[locale]/(rassed)/rassed/page.tsx:24-27` fetches `GET /dashboard/rassed` once; `:47` passes
  `riskAccess={data.risk_access}` to the offer timeline; `:57` renders
  `<Watchlist watchlist={data.watchlist} locale={locale} t={t} />` (no access prop).
- `web/components/rassed/watchlist.tsx:24-33` `riskText(row, t)` (module-private) gives the risk text;
  `:142` renders it in `<span className="watch-risk">`. The section carries `dir="rtl"` in Arabic. The
  hidden accessible table has 8 columns, `["lot","opening","j120","daysLeft","overrunDays","band","risk","reason"]`
  (`watchlist.tsx:107`), and undated rows fill 8 cells with the reason last (`:104`).
- `web/lib/rassed-dashboard.ts:35` `RiskStatus = "computed" | "expired" | "simulation_failed" | "restricted"`;
  `:36` `RiskAccess = "full" | "restricted"`; `:164-185` the web `WatchRow` type (no step field).
- `platform/modules/insights/adapters/http.py:15-33`: the route calls
  `contract.rassed_dashboard(filters, include_risk=has_any_role(user, RISK_READERS))`.
  `platform/app/access.py:89` opens the route to every tender reader; risk gating is only `include_risk`.
- `platform/modules/insights/contract.py:36` `RISK_READERS`; `platform/app/tests/test_api_rassed_dashboard.py:77`
  already pins `RISK_READERS == access.PLANNING`.
- `platform/modules/insights/dashboard_context.py:152-157`: when `include_risk`, one call
  `proc_or.lot_risks_for(ids, settings, lots=all_lots, as_of=as_of)` over the lots passing
  `eligible_for_risk` (`:82-83`: timeline status, dated, **not expired**). `DashboardContext` (`:22-36`)
  holds `risks`, `risk_failures`, `run_info`; no step.
- `platform/modules/insights/dashboard_timeline.py:42-62` `_timeline_row`: `risk_status` is `"expired"` when
  the lot is expired (for every reader, risk or not), else `"restricted"` without risk access, else
  `"computed"` when a band exists, else `"simulation_failed"`. `:155-166` `_watch_row` builds the `WatchRow`.
- `platform/modules/insights/contract.py:204-223` `WatchRow` (no step field).
- `platform/modules/proc_or/contract.py:429-437` `lot_risks_and_steps(lot_ids, settings, lots, as_of) ->
  LotRiskStepBatch`; at most `MAX_LOTS_PER_CALL = 200` distinct ids (`:21`), a repeated id or more ids raise
  `ValueError`. `LotRiskStep` (`:161-164`) = `lot_id`, `risk: LotRisk`, `critical_path: CriticalPathResult | None`.
  `CriticalPathResult.remaining_bottleneck_step` (`:99`), `LotRisk.current_step` (`:114`).
- `platform/modules/proc_or/service.py:163-186` `lot_risks_and_steps`: risk and critical path are computed
  **in one `try`** (`:177-184`); if the path raises, the lot goes to `failed` and its already computed risk
  is dropped. `platform/modules/proc_or/tests/test_contract_lot_risks_and_steps.py:129-146` pins exactly
  that (lot `2.1`, whose path raises, is absent from `batch.lots` and present in `failed`). The risk-only
  `service.lot_risks_for` (`:150-160`) keeps such a risk.
- `platform/modules/proc_or/contract.py:421-426` `lot_risks_for` has no id bound.
- `platform/modules/proc_assistant/tools.py:110-114` `_blocking_step(risk, path)`: the path's
  `remaining_bottleneck_step`, else `risk.current_step`, else None. This is the only definition of "blocking
  step" in the code; `tools.py:141` chunks `lot_risks_and_steps` by `MAX_LOTS_PER_CALL`, `:151` and `:249`
  call `_blocking_step`; `tools.py:97` renders "étape bloquante : " + `labels.step_label(step)`, and
  `labels.py:125-128` turns a None step into "étape non déterminée" / "مرحلة غير محددة".
- Step codes: `platform/modules/proc_contracts/contract.py:19-22` `STEPS` = `tuneps_insertion, opening,
  sent_for_evaluation, evaluation_report, commission_submission, board_date, signature_date` (plain `str`).
- `platform/app/tests/test_api_rassed_dashboard.py:202-209` serves 300 dated open lots to a risk reader and
  expects 200 in under 20 s; all 300 are eligible, so a single `lot_risks_and_steps` call would raise. It
  checks only status, time and the lot count.
- Messages: `web/messages/{fr,ar}.json` `charts.watchlist.*` (fr `:402-427`); `charts.steps.*` holds noun
  labels for the charts, lacks `tuneps_insertion`, and is pinned by `web/tests/dashboard-messages.test.ts:142-165`.
- Closed branch `origin/feat/74-risk-dashboard`: `web/lib/risk.ts` `blockingStep` (reads `current_step`
  only) and `web/components/risk-line.tsx` (step text, else an expired text when `flags` has `expired`), with
  a `risk.step.*` table in phrase form for all 7 codes.

**What does not exist**

- No blocking-step field anywhere on the dashboard path: not on `DashboardContext`, the insights `WatchRow`,
  the web `WatchRow`, nor in the messages.
- `insights` never calls `lot_risks_and_steps`, and `load_context` does not chunk.
- No public "blocking step" rule in `proc_or`'s contract; the rule is private to `proc_assistant`.
- No way for `lot_risks_and_steps` to return a risk without its path.
- No `blocking` message keys under `charts.watchlist`; no exported pure helper in `watchlist.tsx`; no
  `.watch-risk` rule in `watchlist.css` (so no CSS is needed for a sibling span).
- No web test for step labels in phrase form; no backend test of a step on the dashboard route.
- No stub or `NotImplementedError` on this path.

## Approach

1. **The batch keeps a risk whose path fails.** In `proc_or/service.py` `lot_risks_and_steps`, the risk is
   computed in its own `try` (a failure there goes to `failed`, as today); the critical path in a second
   `try`. If the path raises, the lot is returned in `lots` with its risk, `critical_path=None` and a new
   marker `LotRiskStep.path_error: str | None = None` set to the exception class name; the warning log
   carries the lot id and class only, as today.
2. **One rule, in `proc_or`'s contract.** Add `blocking_step(risk: LotRisk, path: CriticalPathResult | None)
   -> str | None` (the body of `proc_assistant`'s `_blocking_step`) and `blocking_step_of(entry: LotRiskStep)
   -> str | None`, which is None when `entry.path_error` is set and `blocking_step(entry.risk,
   entry.critical_path)` otherwise. The briefing's `_blocking_step` delegates to the first; its batch caller
   (`tools.py:151`) uses the second, so a path-failed lot shows the briefing's "étape non déterminée" rather
   than a guessed step. The briefing and the dashboard can never name different steps for one lot.
3. **`insights` switches to the batch with steps.** `load_context` calls `proc_or.lot_risks_and_steps`
   instead of `lot_risks_for`, on the same ids (deduplicated, order kept), in chunks of at most
   `proc_or.MAX_LOTS_PER_CALL` (read at call time from the contract module, so tests can lower it), every
   chunk with the same `settings`, `lots=all_lots` and `as_of`. Results of **every** chunk are merged into
   `risks`, `risk_failures` and a new `blocking_steps: dict[str, str | None]` (`proc_or.blocking_step_of`).
   `run_info` is the first chunk's (seed, settings, date and portfolio samples are the same for every
   chunk); with no eligible lot, one call with an empty list keeps today's behaviour (a `run_info` exists).
4. **`WatchRow.blocking_step: str | None = None`** on the insights contract; `_watch_row` sets it to
   `ctx.blocking_steps.get(lot.id)` **only when `row.risk_status == "computed"`**, else None. Timeline rows
   are unchanged.
5. **Web.** The web `WatchRow` gains `blocking_step: string | null`. A new pure module
   `web/lib/watch-blocking.ts` decides the text: `blockingText(row, access, t)`. `Watchlist` takes a new
   `riskAccess: RiskAccess` prop (the page passes `data.risk_access`, as it already does for the timeline),
   renders the text in `<span className="watch-step">` right after `.watch-risk`, and adds a `blocking`
   column after `risk` in the accessible table. Labels live under `charts.watchlist.blocking.*`, with
   #150's phrase-form step table and the ruled label "Étape bloquante : {step}" / "المرحلة المعرقلة : {step}".

Rejected: reading only `LotRisk.current_step` through the existing `lot_risks_for` (what #150 did). It
avoids the call swap, but the issue names #164's blocking step and the briefing already uses the
remaining-bottleneck rule; two screens would disagree on the same lot. Rejected: falling back to
`current_step` when the path fails; the ruling is that the step is then absent. Rejected: deciding the
expired line on the back end with a sentinel step; `risk_status` already carries "expired" and the page
already has `risk_access`.

### Rules, each with the test that fails if it is broken

- **R1 Restricted readers get nothing.** With `include_risk=False`, `proc_or` is not called and every watch
  row's `blocking_step` is None; on the route, an `evaluation_member` gets `blocking_step: null` on every
  watch row. Tests: U2 `test_restricted_watch_rows_have_no_blocking_step`,
  `test_restricted_load_does_not_simulate` (renamed key), app `test_non_planning_reader_gets_no_risk_field`
  (extended).
- **R2 The web shows no blocking line without full risk access**, whatever the row says (including expired
  rows, which carry `risk_status: "expired"` for every reader). Tests: U3 `blockingText` restricted cases and
  the restricted render in `watchlist.test.tsx`.
- **R3 Only computed rows carry a step.** Expired, `simulation_failed` and restricted rows have
  `blocking_step` None. Test: U2 `test_blocking_step_only_on_computed_rows`.
- **R4 The text comes from a fixed table; an unknown code shows nothing** (never a raw code). The table's
  keys equal `proc_contracts` `STEPS`. Tests: U3 label mapping, parity and unknown-code cases.
- **R5 The swap changes no risk figure, even when a path fails.** For a lot whose critical path raises,
  `lot_risks_and_steps` returns the same `LotRisk` as `lot_risks_for`, `path_error` set, and no blocking
  step; on the dashboard that lot stays `computed` with its risk and no step. Tests: U1
  `test_a_lot_whose_path_fails_keeps_its_risk`, U2 `test_path_failure_keeps_risk_without_step` and
  `test_risks_equal_the_risk_only_batch`.
- **R6 Every call stays within the bound, and every chunk's results are kept.** Each call gets at most
  `MAX_LOTS_PER_CALL` distinct ids; the chunks cover every eligible id once, in order; the context holds the
  risk, step and failure of lots from every chunk, not only the last. Tests: U2
  `test_batch_is_called_in_bounded_chunks` (bound lowered to 2; 4 and 5 lots) and
  `test_every_chunk_is_kept_on_450_lots` (real bound, 3 chunks), plus the existing 300-lot route test.

## Work units

### U1: `proc_or` keeps a risk whose path fails, and owns the blocking-step rule

- **Module:** `platform/modules/proc_or`, `platform/modules/proc_assistant` (one call site, one test)
- **Depends on:** none
- **Files:** `platform/modules/proc_or/service.py`, `platform/modules/proc_or/contract.py`,
  `platform/modules/proc_or/tests/test_contract_lot_risks_and_steps.py`,
  `platform/modules/proc_or/tests/test_blocking_step.py` (new), `platform/modules/proc_assistant/tools.py`,
  `platform/modules/proc_assistant/tests/test_tools.py`. Nothing else.
- **Change:**
  - `proc_or/contract.py`:
    - `LotRiskStep` gains `path_error: str | None = None` with the comment
      `# exception class name when the critical path failed; the risk is kept, the step is unknown`. Update
      the `critical_path` comment ("None when the lot is not open, has no step date, or its path failed").
    - New pure function `blocking_step(risk: LotRisk, path: CriticalPathResult | None) -> str | None`,
      docstring "The step still blocking the lot: the path's remaining bottleneck, else the lot's current
      step." Body: `if path is not None and path.remaining_bottleneck_step: return path.remaining_bottleneck_step`;
      `return risk.current_step or None`.
    - New pure function `blocking_step_of(entry: LotRiskStep) -> str | None`: `None` if `entry.path_error`
      else `blocking_step(entry.risk, entry.critical_path)`. Docstring says a failed path gives no step.
    - `lot_risks_and_steps` docstring: "a lot whose risk fails is reported in `failed`; a lot whose critical
      path fails keeps its risk, with `path_error` set and no path".
  - `proc_or/service.py` `lot_risks_and_steps` (`:177-184`): first `try` computes `risk` (on exception: the
    existing warning and `failed.append(...)`, then `continue`); then `path, path_error = None, None`; if the
    lot status is in `OPEN_STATUSES`, a second `try` computes the path, and on exception logs
    `log.warning("critical path not computed for lot %s: %s", lot_id, type(exc).__name__)` and sets
    `path_error = type(exc).__name__`; append `LotRiskStep(lot_id=..., risk=risk, critical_path=path,
    path_error=path_error)`. The message text never includes `str(exc)`.
  - `proc_assistant/tools.py`: `_blocking_step` (`:110-114`) keeps its name and signature, body becomes
    `return or_contract.blocking_step(risk, path)`. At `:151`, replace
    `_blocking_step(found.risk, found.critical_path)` by `or_contract.blocking_step_of(found)`. Nothing else.
- **Tests:**
  - `test_contract_lot_risks_and_steps.py::test_a_failing_lot_is_reported_not_raised` (`:129`, the pinned
    behaviour, rewritten and renamed `test_a_lot_whose_path_fails_keeps_its_risk`): with `critical_path`
    raising for `2.1`, `[e.lot_id for e in batch.lots] == ["1", "2.1", "2.2"]`; the `2.1` entry has
    `critical_path is None`, `path_error == "ZeroDivisionError"`, `contract.blocking_step_of(entry) is None`,
    and `entry.risk == contract.lot_risks_for(["2.1"], S, lots=portfolio, as_of=AS_OF).risks[0]`;
    `batch.failed == [LotRiskFailure(lot_id="99", error="not_found")]`; the log has `2.1` and
    `ZeroDivisionError` and not "secret detail". Keep the other log assertions of the original test.
  - same file, new `test_a_lot_whose_risk_fails_is_reported_not_raised`: patch `service.lot_risk` to raise
    for `2.1` → `2.1` is in `failed` with the class name and absent from `lots` (today's contract for a risk
    failure, still pinned).
  - same file: the other entries (`1`, `2.2`) have `path_error is None`.
  - `test_blocking_step.py` (new; build `LotRisk`, `CriticalPathResult`, `LotRiskStep` directly):
    path with `remaining_bottleneck_step="board_date"` and `current_step="evaluation_report"` → `"board_date"`;
    path None → `current_step`; path with `remaining_bottleneck_step=None` or `""` → `current_step`; both
    None → None; `current_step=""` and no path → None; `blocking_step_of` with `path_error="ValueError"` and
    a `current_step` set → None; `blocking_step_of` without `path_error` equals `blocking_step`.
  - `proc_assistant/tests/test_tools.py::test_a_lot_whose_path_failed_has_an_undetermined_step` (new):
    monkeypatch `or_contract.lot_risks_and_steps` (as the file already does at `:274`) to return one lot
    with a risk of 0.9, `current_step="opening"`, `critical_path=None`, `path_error="ZeroDivisionError"`;
    `tools.lots_at_risk(language="fr")` lists the lot with its risk and "étape bloquante : étape non
    déterminée", not "ouverture des offres". Fails before the `:151` change (the fallback would name the
    current step). Existing tests in the file stay green unchanged.
- **Done when:** from `platform/`, `lint-imports` and
  `pytest -rs modules/proc_or modules/proc_assistant app/tests/test_briefing_end_to_end.py` are green.

### U2: insights fetches steps in bounded chunks and puts `blocking_step` on watch rows

- **Module:** `platform/modules/insights`, plus the route test in `platform/app/tests`
- **Depends on:** U1 (calls `proc_or.blocking_step_of`, reads `LotRiskStep.path_error`)
- **Files:** `platform/modules/insights/dashboard_context.py`, `platform/modules/insights/dashboard_timeline.py`,
  `platform/modules/insights/contract.py`, `platform/modules/insights/tests/dashboard_helpers.py`,
  `platform/modules/insights/tests/test_dashboard_context.py`, `platform/modules/insights/tests/test_contract.py`,
  `platform/modules/insights/tests/test_dashboard_watchlist.py`,
  `platform/app/tests/test_api_rassed_dashboard.py`. Eight files (accepted by the ruling), all small edits;
  nothing else (not `access.py`, not `test_access.py`, not `app/api.py`: the route and its policy do not
  change).
- **Change:**
  - `dashboard_context.py`: `DashboardContext` gains `blocking_steps: dict[str, str | None] =
    field(default_factory=dict)` (after `risk_failures`). In `load_context`, replace the `lot_risks_for`
    block (`:152-157`) by: `ids = list(dict.fromkeys(lot.id for lot in lots if eligible_for_risk(lot, as_of)))`;
    `size = proc_or.MAX_LOTS_PER_CALL` (attribute read at call time); loop over
    `range(0, max(len(ids), 1), size)` so that an empty id list still makes one call; for each chunk call
    `proc_or.lot_risks_and_steps(chunk, settings, lots=all_lots, as_of=as_of)`; **accumulate** across chunks
    (update the dicts, never reassign them inside the loop): for each `entry` in `batch.lots`,
    `risks[entry.lot_id] = entry.risk` and `steps[entry.lot_id] = proc_or.blocking_step_of(entry)`; for each
    `f` in `batch.failed`, `failures[f.lot_id] = f.error`; `run_info` = the first batch's. A path failure is
    not a risk failure: such a lot is in `risks`, not in `failures`. Do not catch exceptions around the call
    (today's behaviour: per-lot failures come back in `failed`). Pass `blocking_steps=steps`. Update the
    docstring ("risk and blocking step").
  - `contract.py` (insights): `WatchRow` gains `blocking_step: str | None = None` after `risk_label`, with
    the comment `# proc_or step code blocking the lot; None unless risk_status == "computed"`.
  - `dashboard_timeline.py` `_watch_row`: `blocking_step=ctx.blocking_steps.get(lot.id) if row.risk_status ==
    "computed" else None`.
  - `tests/dashboard_helpers.py` `context(...)`: new keyword `steps: dict[str, str | None] | None = None`,
    passed as `blocking_steps=dict(steps or {})`.
  - `tests/test_dashboard_context.py` and `tests/test_contract.py`: every fake of `proc_or.lot_risks_for`
    becomes a fake of `proc_or.lot_risks_and_steps` returning `proc_or.LotRiskStepBatch(lots=[LotRiskStep(
    lot_id=r.lot_id, risk=r, critical_path=None) ...], failed=..., run_info=...)`; the call-count key becomes
    `"lot_risks_and_steps"`. Keep every existing assertion's meaning.
- **Tests** (new ones, all fail before the change):
  - `test_dashboard_context.py::test_loader_collects_blocking_steps`: fake batch returns two lots, one with a
    path whose `remaining_bottleneck_step="board_date"`, one with no path and `current_step="evaluation_report"`
    → `ctx.blocking_steps == {"1": "board_date", "2": "evaluation_report"}`.
  - `test_dashboard_context.py::test_path_failure_keeps_risk_without_step` (R5): fake batch returns a lot
    with a risk, `current_step` set and `path_error="ZeroDivisionError"` → `ctx.risks` has it,
    `ctx.risk_failures` does not, `ctx.blocking_steps[id] is None`; `build_watchlist(ctx)` gives that row
    `risk_status == "computed"`, its risk, and `blocking_step is None`.
  - `test_dashboard_context.py::test_batch_is_called_in_bounded_chunks`: `monkeypatch.setattr(proc_or,
    "MAX_LOTS_PER_CALL", 2)`; with 4 eligible lots → 2 calls of 2 ids; with 5 → 3 calls (2, 2, 1); the
    concatenated ids equal the eligible ids in order, no id twice, every call has `lots` = the whole
    portfolio and the same `as_of` and `settings`; `ctx.run_info` is the first call's.
  - `test_dashboard_context.py::test_every_chunk_is_kept_on_450_lots` (R6, real bound): 450 eligible lots;
    the fake batch returns, for each asked id, a risk and a path with a distinct `remaining_bottleneck_step`
    taken from `STEPS` by index, except one lot per chunk (the first id of each chunk) which it reports in
    `failed` with `error="TypeError"`. Assert 3 calls (200, 200, 50); `len(ctx.risks) == 447` and its keys
    are every eligible id but the 3 failed ones; `ctx.blocking_steps` has the same 447 keys with the
    expected step each; `ctx.risk_failures == {<3 ids>: "TypeError"}`. A loader that keeps only the last
    chunk fails this test.
  - `test_dashboard_context.py::test_empty_eligible_set_still_returns_run_info`: no eligible lot → exactly
    one call with `[]`, `ctx.run_info is not None`.
  - `test_dashboard_context.py::test_restricted_load_does_not_simulate` (existing, renamed key): no
    `lot_risks_and_steps` call and `ctx.blocking_steps == {}`.
  - `test_dashboard_context.py::test_risks_equal_the_risk_only_batch` (R5): with the real `proc_or` (no fake
    for the batch; fake `contracts` sources as the file already does) and a portfolio of 2 to 3 eligible lots
    with step dates, `load_context(...).risks` equals
    `{r.lot_id: r for r in proc_or.lot_risks_for(ids, ORSettings(), lots=..., as_of=AS_OF).risks}`.
  - `test_dashboard_watchlist.py::test_blocking_step_only_on_computed_rows` (R3): one computed lot with
    `steps={id: "evaluation_report"}` → `"evaluation_report"`; an expired lot (`opening=-130`) given a step
    in `steps` anyway → None; a failed lot (`failures={id: "ValueError"}`) with a step → None.
  - `test_dashboard_watchlist.py::test_restricted_watch_rows_have_no_blocking_step` (R1):
    `context([...], include_risk=False, steps={id: "board_date"})` → every row's `blocking_step is None`.
  - `app/tests/test_api_rassed_dashboard.py`: in `test_planning_user_sees_risk`, every watch row with
    `risk_status == "computed"` has `blocking_step` in `STEPS` (import from
    `modules.proc_contracts.contract`), at least one such row exists, and expired watch rows have
    `blocking_step is None`. In `test_non_planning_reader_gets_no_risk_field`, every watch row has
    `blocking_step is None`. `test_dashboard_on_300_lots_is_fast` stays unchanged and green (two real chunks
    on the route).
- **Done when:** from `platform/`, `lint-imports` and
  `pytest -rs modules/insights app/tests/test_api_rassed_dashboard.py app/tests/test_insights_wiring.py` are
  green, and the full `pytest -rs` is green.

### U3: the watchlist shows "Étape bloquante : <étape>" in fr and ar

- **Module:** `web/`
- **Depends on:** none in code (it codes against the API shape fixed by this plan: `WatchRow.blocking_step:
  string | null`, a `STEPS` code or null, non-null only when `risk_status === "computed"`).
- **Files:** `web/lib/rassed-dashboard.ts`, `web/lib/watch-blocking.ts` (new),
  `web/components/rassed/watchlist.tsx`, `web/app/[locale]/(rassed)/rassed/page.tsx`, `web/messages/fr.json`,
  `web/messages/ar.json`, `web/tests/watch-blocking.test.ts` (new), `web/tests/watchlist.test.tsx`. Eight
  files (accepted by the ruling). Nothing else (no CSS: `.watch-risk` has no rule today and the new span
  follows it).
- **Change:**
  - `rassed-dashboard.ts`: `WatchRow` gains `blocking_step: string | null;` after `risk_label`.
  - `watch-blocking.ts` (new, pure, no React, no next-intl import):
    - `export const BLOCKING_STEPS = ["tuneps_insertion", "opening", "sent_for_evaluation", "evaluation_report",
      "commission_submission", "board_date", "signature_date"] as const;`
    - `type Translator = (key: string, values?: Record<string, number | string>) => string;`
    - `export function blockingText(row: Pick<WatchRow, "risk_status" | "blocking_step">, access: RiskAccess,
      t: Translator): string`: `""` if `access !== "full"`; `""` if `row.risk_status === "restricted"`;
      `t("charts.watchlist.blocking.expired")` if `row.risk_status === "expired"`; if `row.risk_status ===
      "computed"` and `row.blocking_step` is one of `BLOCKING_STEPS`,
      `t("charts.watchlist.blocking.label", { step: t(\`charts.watchlist.blocking.steps.${row.blocking_step}\`) })`;
      otherwise `""`.
  - `watchlist.tsx`: props gain `riskAccess: RiskAccess`; after the `.watch-risk` line, render
    `{blocking ? <span className="watch-step">{blocking}</span> : null}` with `blocking = blockingText(row,
    riskAccess, t)`; the accessible table gets a `"blocking"` column right after `"risk"` (9 columns), dated
    rows put `blockingText(...)` there, undated rows put `""` there (reason stays last).
  - `page.tsx:57`: pass `riskAccess={data.risk_access}` to `<Watchlist>`.
  - Messages, under `charts.watchlist` in both files (same key order in fr and ar):
    - `columns.blocking`: fr `"Étape bloquante"`, ar `"المرحلة المعرقلة"`.
    - `blocking.label`: fr `"Étape bloquante : {step}"`, ar `"المرحلة المعرقلة : {step}"`.
    - `blocking.expired`: fr `"Offres expirées, contrat non signé"`, ar `"انقضت صلاحية العروض دون إمضاء العقد"`.
    - `blocking.steps` fr: `tuneps_insertion` "insertion sur TUNEPS", `opening` "ouverture des plis",
      `sent_for_evaluation` "envoi en évaluation", `evaluation_report` "rapport d’évaluation",
      `commission_submission` "passage en commission", `board_date` "séance du conseil d’administration",
      `signature_date` "signature du contrat".
    - `blocking.steps` ar: `tuneps_insertion` "الإدراج في منظومة تونبس", `opening` "فتح الظروف",
      `sent_for_evaluation` "الإحالة على التقييم", `evaluation_report` "تقرير التقييم",
      `commission_submission` "العرض على اللجنة", `board_date` "جلسة مجلس الإدارة",
      `signature_date` "إمضاء العقد".
- **Tests:**
  - `web/tests/watch-blocking.test.ts` (new; real translator from the fr/ar catalogues through next-intl
    `createTranslator`, as `watchlist.test.tsx:14-19` does):
    - label mapping: for each of the 7 codes, fr gives exactly `"Étape bloquante : " + <fr label above>` and
      ar exactly `"المرحلة المعرقلة : " + <ar label above>` (expected strings spelled out in the test, not
      rebuilt from the catalogue);
    - parity: `BLOCKING_STEPS` equals the `STEPS` tuple parsed from `platform/modules/proc_contracts/contract.py`
      (same regex as `web/tests/dashboard-messages.test.ts:159-163`), and both catalogues have a
      `charts.watchlist.blocking.steps.<code>` for each;
    - expired with `"full"` → the expired sentence in fr and ar;
    - restricted case (R2): with access `"restricted"`, every combination (`computed` + a step, `expired`,
      `simulation_failed`, `restricted`) returns `""`; with access `"full"` and `risk_status: "restricted"`
      (and a step set) returns `""`;
    - `computed` with `blocking_step: null` → `""`; `computed` with an unknown code `"not_a_step"` → `""` and
      the result does not contain the code; `simulation_failed` with a step → `""`.
  - `web/tests/watchlist.test.tsx`: the `row()` helper gets `blocking_step: null` by default; every render
    passes `riskAccess` (default `"full"`); new cases:
    - a computed row with `blocking_step: "evaluation_report"` renders
      `<span class="watch-step">Étape bloquante : rapport d’évaluation</span>` in fr and
      `<span class="watch-step">المرحلة المعرقلة : تقرير التقييم</span>` in ar, and the table's cell 7 holds
      the same text;
    - an expired row in full access renders the expired sentence in `.watch-step`;
    - restricted: `riskAccess: "restricted"` with a restricted row and with an expired row → no `watch-step`
      in the HTML, no "Étape bloquante", and table cell 7 is `""`.
    - Update existing assertions that index the table so the risk stays cell 6 and the reason moves to cell 8.
- **Done when:** from `web/`, `npm run typecheck` and `npm test` are green (including `web/tests/i18n.test.ts`
  key parity and Arabic-script checks), and `npm run build` succeeds.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U3 | No dependency; U1 is Python in `proc_or`/`proc_assistant`, U3 is `web/` only; no shared file |
| 2 | U2 | Calls `proc_or.blocking_step_of` and reads `path_error` from U1; shares no file with U1 or U3 |

U3 does not wait for U2: it codes against the field fixed in this plan, and its tests use fixtures.

## Test strategy

Three points of truth: this plan's rules R1 to R6 and the issue's Done when; the tests named in each unit,
written against those rules (expected strings spelled out, not read back from the code under test); the
code. Commands: from `platform/`, `lint-imports` then `pytest -rs` (CI sets `AFI_TESTS_FORBID_SKIPS=1`;
none of the touched tests needs AFI data and none may skip); from `web/`, `npm run typecheck`, `npm test`,
`npm run build`. The route test runs the real `proc_or` on an in-memory portfolio, so it proves the
contract, the chunking and the gating together; the 450-lot loader test proves that every chunk's results
are kept; the path-failure tests at both levels prove no computed risk is lost. Nothing needs AFI's files.
Visual layout in RTL at narrow width is checked by hand (see Verification).

## Edge cases

- More than 200 eligible lots (300-lot route test, 450-lot loader test); exactly a multiple of the bound
  and one more (4 and 5 with the bound at 2).
- No eligible lot: one call with `[]`, `run_info` still set, no step.
- A duplicate lot id in the selection: deduplicated before the call (a repeat would raise `ValueError`).
- A lot whose critical path raises: risk kept and shown, no step on the dashboard, "étape non déterminée"
  in the briefing.
- A lot whose risk raises: in `failed`, shown as "risque non calculé", no step (unchanged).
- Expired lot: never simulated, `blocking_step` None, the web says "Offres expirées, contrat non signé" to a
  risk reader only.
- A computed lot with no path and no current step (not expected, since a simulated lot always has a
  `current_step`): `blocking_step` None, nothing shown; the route test asserts it does not happen on the
  fixture portfolio.
- A future step code the web does not know: nothing shown, never the raw code.
- A restricted reader looking at an expired lot: no blocking line (the band and "expiré depuis N j" stay,
  as today).

## Project rules

- **Numbers from code.** The step is chosen by `proc_or.blocking_step_of` from `proc_or`'s computed critical
  path and simulation; the text is a fixed table. No model is involved anywhere on this path.
- **Humans decide.** Read-only display; nothing is awarded, approved, signed, notified or paid.
- **Data protection.** No model call. The new fields are a step code and an exception class name, not a
  name, amount or estimate; the step reaches only risk readers, and `path_error` never leaves `proc_or`'s
  consumers (it is not put on the dashboard payload). The new log line carries the lot id and class only.
  No confidential key is added to the payload (`test_response_carries_no_confidential_field` stays green).
- **Citations.** No legal statement.
- **Languages.** French and Arabic messages; the Arabic text renders inside the section's `dir="rtl"`; code
  and identifiers in English.
- **Module boundaries.** `insights` uses only `modules.proc_or.contract` (already imported at
  `dashboard_context.py:10-11`); `proc_assistant` already imports `proc_or.contract` (`tools.py:19`).
  No new cross-module import; `lint-imports` stays green.
- **Labels on thin data.** The risk keeps its "simulé" label; the step line is a consequence of that
  simulation and sits next to it.

## Interaction surface

- `proc_or/contract.py`: two added functions and one optional field on `LotRiskStep` (default None, so
  existing constructors, including test fakes in `proc_assistant/tests/test_tools.py:90-91`, keep working).
- `proc_or/service.py` `lot_risks_and_steps`: a path failure moves a lot from `failed` to `lots`. Its
  consumers: `proc_assistant/tools.py:141-153` (the lot is now listed with its risk and an undetermined
  step instead of "non calculable"; covered by the new briefing test) and, after U2, `insights`. The
  per-tender `tender_risk` path is untouched.
- `proc_assistant/tools.py:110-114`: `_blocking_step` delegates; `:249` is unchanged; `:151` uses
  `blocking_step_of`.
- `insights` `load_context`: consumers are every dashboard builder through `DashboardContext`
  (`dashboard.py:17-27`, `service.py:36`, `contract.py:326` `expiry_watchlist`). `risks`, `risk_failures` and
  `run_info` keep their types and values (R5). Tests that faked `lot_risks_for`
  (`test_dashboard_context.py:196-262`, `test_contract.py:65`) are rewritten in U2.
- `WatchRow` (insights contract): a new optional field with a default; `test_dashboard_missing_fields.py`
  round-trips `Watchlist.model_validate(...)` and keeps working. `TimelineRow` unchanged.
- Route `GET /dashboard/rassed`: same path, same policy (`access.py:89`); one more key per watch row.
  `access.py`, `test_access.py`, `app/api.py` are not touched.
- Web: `page.tsx` passes one more prop; `Watchlist` is rendered only there (grep: page and its test).
  The accessible table grows a column.
- Roles: risk readers (`procurement_officer`, `committee_secretariat`, `director_general`) see the line;
  every other tender reader gets `blocking_step: null` and no line.
- Events, jobs, schema: none (no table, no migration, no event).
- Performance: the batch also computes critical paths, and 300 lots now take two calls; the 300-lot route
  test (< 20 s) is the guard.

## Risks and open questions

- Resolved by ruling: the label is "Étape bloquante : <étape>" / "المرحلة المعرقلة : <المرحلة>", the value is
  #164's blocking step (remaining bottleneck of the critical path, else the current step).
- Non-blocking: the ruled Arabic label "المرحلة المعرقلة" differs by one word from the briefing's
  "المرحلة المعطلة" (`proc_assistant/tools.py:97`). The plan follows the ruling for the screen and leaves the
  briefing's text alone (out of scope); aligning them is a one-line follow-up if wanted.
- Non-blocking: the 300-lot route test's 20 s budget with critical paths added; if it fails, the fix is in
  `proc_or`'s cost, not in loosening the test.
- No open blocker: #146 is closed and #164 is merged into the base.

## Verification

1. From `platform/`: `lint-imports`, `pytest -rs`. From `web/`: `npm run typecheck`, `npm test`,
   `npm run build`.
2. Real path: `docker compose up`, sign in as a planning role, open `/fr/rassed` then `/ar/rassed`: each
   watchlist row with a simulated risk shows "Étape bloquante : …" / "المرحلة المعرقلة : …" next to it, right
   to left in Arabic; an expired row shows the expired sentence. Sign in as an evaluation member: the
   restricted notice shows and no blocking line appears. `curl` the route as both roles and compare
   `blocking_step`.
3. Regression signals: a dashboard 500 on a large portfolio (chunking), a risk figure that moved or turned
   into "risque non calculé" (R5), lots missing a risk past the 200th (R6), a raw step code on screen.

## Out of scope

- Showing the step on the offer timeline, the ledger or any other screen.
- Changing how `proc_or` chooses the blocking step or computes risk.
- A step for lots without a computed risk (undated, not open, failed).
- Reworking `charts.steps.*` (noun labels for charts) or the briefing's own wording.

## Design review

Codex round 1 (`gpt-6.1-sol`, effort `max`), both read-only, plus the decision-maker's rulings posted on
#167. No round 2.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** SOUND WITH FIXES
- **Raised and fixed:**
  - Red team (major) and audit (minor): a lot whose critical path raises lost its computed risk in
    `lot_risks_and_steps` (`proc_or/service.py:177-184`, pinned by
    `test_contract_lot_risks_and_steps.py:129`), so the swap would have turned it into "simulation_failed"
    and broken R5. Ruling 1 applied: the batch now keeps the risk with `path_error` set and no step
    (Approach 1-2, U1); the pinned test is rewritten; the briefing uses `blocking_step_of` so a failed path
    gives "étape non déterminée"; named tests `test_a_lot_whose_path_fails_keeps_its_risk` (U1),
    `test_path_failure_keeps_risk_without_step` (U2) and
    `test_a_lot_whose_path_failed_has_an_undetermined_step` (U1, briefing). U1 grew from 3 to 6 files; the
    waves keep no shared file.
  - Audit (major): cross-chunk aggregation was untested; a loader keeping only the last chunk would have
    passed. Ruling 2 applied: `test_every_chunk_is_kept_on_450_lots` (3 chunks, risk, step and failure of
    every lot asserted) and the loader rule "accumulate, never reassign" (R6, U2).
  - Ruling 0: the label is the briefing's "Étape bloquante : <étape>" / "المرحلة المعرقلة : <المرحلة>",
    not "En attente de". Message keys moved from `charts.watchlist.waiting.*` to `charts.watchlist.blocking.*`,
    the helper is `web/lib/watch-blocking.ts` `blockingText`, and the tests' expected strings changed.
- **Raised and rejected:**
  - Audit (major): U2 and U3 have eight files each, over the ~5-file guide. Ruling 3 accepted them as they
    are: every edit is small, and U2's test rewrites are forced by the call swap.
- **Could not be checked:** neither run executed tests, the web build, performance or RTL layout (read-only,
  no installed dependencies). The audit confirmed the existing `lint-imports` contracts pass.
