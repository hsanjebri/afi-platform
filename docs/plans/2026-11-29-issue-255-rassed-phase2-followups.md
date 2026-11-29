# Rassed phase 2 follow-ups: no contract money on the dashboard, unsolved schedule, uncomputed risks, Tunis week

- **Issue:** #255 (follow-up of PR #240 / issue #77)
- **Status:** Audited (Codex round 1, both SOUND WITH FIXES), fixes applied
- **Kind / product:** features · rassed (bug)
- **Base:** `origin/main` at `0bc08ce` (merge of PR #253)
- **Branch / worktree:** `issue-255-rassed-phase2-followups`,
  `/mnt/c/Users/yager/Desktop/projects/hackathons/AFI-wt/issue-255-rassed-phase2-followups`
- **Modules touched:** `platform/modules/insights`, `platform/modules/proc_or` (`ScheduleRequest.as_of`, `SOLVED_STATUSES`),
  `platform/modules/proc_drafts`, `platform/kernel` (new clock helper), `platform/app/tests`, `web/`
- **Plan item:** R2-07 · phase 2 · wave 3
- **Date:** 2026-11-29

## Context

PR #240 shipped the Rassed phase 2 charts and the Monday brief while a second pipeline was building the same
issue. The rulings recorded on #77 after its audit round 1 are binding and #240 does not follow four of them:
no amount per contract in a dashboard response; a schedule that is not solved is "unavailable", never zero
load; risks that cannot be computed are "unknown", never "no critical lot"; the brief's week follows the real
Africa/Tunis clock and a pinned `AS_OF` only sets the facts' date.

The money item is the priority. The penalty chart serializes, per sample contract, the penalty due, the
uncapped penalty and the cap. Because the cap is a fixed share of the contract value, the cap alone reveals
each contract's value. The only confidentiality check (`CONFIDENTIAL_KEYS`) is a test on the phase 1 route.
This plan replaces the money with shares of each contract's value, removes every per-contract money figure
from the phase 2 response and the brief, and proves it with tests that walk keys, values, logs and model
calls.

Item 4 of the issue (the phase 2 route not served) was fixed by PR #253 and is verified below, not rebuilt.

## Current state

All paths relative to the worktree, at `0bc08ce`.

**Item 4, already done.** `platform/modules/insights/adapters/http.py:58-73` serves
`@router.get("/dashboard/rassed/phase-two", response_model=PhaseTwoCharts)`; `platform/app/access.py:122`
lists it under `READ_TENDERS`; `platform/app/tests/test_api_rassed_phase2.py:15` calls it; the route/policy
consistency tests are `platform/app/tests/test_access.py:72` (`test_policy_covers_every_route_exactly`) and
`:329` (`test_literal_matrix_equals_policy`, matrix entry `:299`). No work.

**Item 5, contract money.**
- `platform/modules/insights/contract.py:288-296` `PenaltyBar`: `penalty`, `uncapped`, `cap` (Decimal TND,
  "the 5 % mark of THIS contract"), `capped`, `flags`. `:299-307` `PenaltyExposureChart.total: Decimal`.
- `platform/modules/insights/contract.py:310-325` `BudgetPoint.committed_cum`, `paid_cum` (TND, monthly
  cumulative) and `BudgetSeries.committed_total`, `paid_total` (TND).
- `platform/modules/insights/dashboard_phase2.py:84-97` `penalties_from` copies `line.penalty`,
  `line.uncapped`, `line.cap` per contract and `exposure.total`. `:100-125` `budget_from` adds each contract's
  `amount_excl_vat` at its start month and each payment at its month.
- Source: `platform/modules/proc_execution/service.py:170` `line_for()` calls `rules.late_penalty(...)` from
  `proc_rules` (the cap lives there). `PenaltyLine.contract.amount_excl_vat` is reachable in `penalties_from`.
  `ExecutionContract.amount_excl_vat` (`proc_execution/contract.py:41`) has **no** `gt=0` constraint, so a zero
  contract value is possible.
- `platform/app/tests/test_api_rassed_dashboard.py:19` `CONFIDENTIAL_KEYS = {"amount_tnd", "awardee",
  "object", "estimated_cost_kdt", "amount"}`, exact recursive key match (`:28-34`), used once (`:108`) on
  `/dashboard/rassed` only. `platform/app/tests/test_api_rassed_phase2.py` asserts the exact per-contract
  amounts and has no confidentiality assertion.
- Access: `include_risk` gates only the committee load; a `finance` reader receives every penalty bar and
  budget point (`test_api_rassed_phase2.py:67`).
- Brief: `platform/modules/proc_drafts/weekly.py:75-79` copies `penalty_total`, `committed_total`,
  `paid_total` (TND strings) into the draft fields; `proc_drafts/contract.py:86-87` requires them;
  `proc_drafts/documents.py:481-487` prints them with `_money`.
- Web: `web/lib/rassed-phase-two.ts:31-64` types and strict parsers (`:162` penalties, `:189` budget) require
  every money field; `web/components/rassed/penalty-chart.tsx:43,55-57,86-110,119` draws and tabulates them;
  `web/components/rassed/budget-chart.tsx` draws the TND cumulative lines; messages
  `web/messages/fr.json:697-733` (`charts.phaseTwo.penalties.total` = "... {total} TND", budget `unitNote` in
  TND), same keys in `ar.json`.
- Logs: the only log on the phase 2 path is `dashboard_phase2.py:79` (exception class name). No logger in
  `weekly.py`. The brief's `DraftCalculation` (`weekly.py:92-95`) holds dates and counts only.
- Models: no inference call in `insights`, `proc_drafts` or `proc_execution` (explorer grep). The inference
  gate works on data levels, not field names.

**Item 1, unsolved schedule.**
- `platform/modules/proc_or/scheduler.py:90-91, 97-98`: a status other than OPTIMAL/FEASIBLE returns
  `Solution(status_name, {}, [0]*n, [0]*m)`; `proc_or/service.py:276-286` still builds every `SessionLoad` with
  its capacity and `used=0`. `ScheduleResult.solver_status: str` (`proc_or/contract.py:239-240`), not an enum;
  values `OPTIMAL`, `FEASIBLE`, `INFEASIBLE`, `MODEL_INVALID`, `UNKNOWN` (time limit).
- `platform/modules/insights/dashboard_phase2.py:56-67` `committee_load_from` never reads `solver_status`;
  `:70-81` `load_committee` returns `(None, "unavailable")` only on an exception.
- Consumers already handle `(None, "unavailable")`: `web/components/rassed/committee-load-chart.tsx`
  (`charts.phaseTwo.committee.unavailable`, fr/ar `:682`), and the brief prints "Charge des séances non
  calculée." for any status other than `computed` (`proc_drafts/documents.py:469-480`). Note: the brief never
  says "Aucune séance complète"; that is the web heading `committeeLoad.room` (`fr.json:647`).

**Item 2, uncomputed risks.**
- `platform/modules/proc_drafts/synthesis.py:219-220` returns `uncomputed_total` and `uncomputed`;
  `weekly.py:69-70` copies only `critical_total` and `critical`.
- `platform/modules/proc_drafts/documents.py:467-468` prints "Aucun lot critique." whenever `critical` is
  empty, including when `critical_total` is `None`. The precedent wording is `_dg_synthesis`
  (`documents.py:238-242`, "Risque non calculable (données manquantes) : ...", with `_more`).
- `proc_drafts/contract.py:79-87` `REQUIRED_FIELDS["weekly_brief"]` lacks both; `dg_synthesis` lists them
  (`:69-70`). `service.py:106-112` `_check_fields` runs on create and on edit.

**Item 3, AS_OF freezes the brief.**
- `platform/kernel/config.py:238-239` `today()` is `self.as_of or date.today()` (server date).
- `platform/modules/proc_drafts/weekly.py:89` `as_of = get_settings().today()`; `:90` the week and the facts
  both come from it; `:96` target `weekly:{week_start}:{fingerprint}`.
- `platform/app/worker.py:45` beat timezone Africa/Tunis; `:52-54` Monday 07:30; `:245-256` the task calls
  `contract.weekly_brief()` with no argument. `service._now` (`proc_drafts/service.py:67-71`) returns
  `datetime.now(UTC)` and refuses a naive datetime.
- `platform/app/tests/test_weekly_brief_job.py` `test_job_creates_a_pending_draft` asserts
  `target.startswith("weekly:2026-11-23:")` on the real clock: it fails from 2026-11-30 on.
- `platform/modules/proc_drafts/tests/test_weekly_brief.py:75` patches `kernel.config.get_settings` with
  `SimpleNamespace(today=lambda: AS_OF)`.

**What does not exist**
- No share-of-value field, no not-computable count on the penalty chart; no handling of a zero contract value.
- No runtime response scrubber; `CONFIDENTIAL_KEYS` is test-only and phase-1-only.
- No status constant for "solved" anywhere; no test with a non-OPTIMAL `solver_status`.
- No `uncomputed_*` in the brief fields, required fields or renderer.
- No shared "today in Africa/Tunis" helper (only private ones in `voice`, `proc_legal`,
  `proc_legal_assistant`, `insights`); no way to separate the week from the facts' date in the brief.
- The brief is French only (no Arabic variant); the web never renders brief fields.

## Approach

Expand, switch, contract, so every wave leaves the suite green:

1. **Wave 1 adds** the safe shapes next to the old ones and the plumbing they need:
   - per-contract shares and counts on the penalty chart;
   - a kernel helper for the Tunis date;
   - an `as_of` on the committee schedule request;
   - the facts date passed through the synthesis risk path;
   - the brief renderer for the new fields.
2. **Wave 2 switches** every consumer to them: the brief, the web, the route test, and the solver-status fix.
3. **Wave 3 removes** the money fields and lands the proof tests on the route.

Rules this plan guarantees, each with the test that fails if it is broken:

- **R1 No per-contract penalty money.** Checked for every role allowed to read the route.
  - **The penalty series** (`penalties` in the `/dashboard/rassed/phase-two` response) carries no money
    figure of a single sample contract, under any key or embedded in any string: no contract value, payment,
    penalty due, uncapped penalty or cap.
  - **The rest of the response, the weekly brief's stored fields and its Word document** carry no penalty
    due, uncapped penalty or cap of a single contract, as a value or inside a string.
  - **No log record** emitted while building the response or the brief carries any of those figures.
  - Allowed: the budget chart's portfolio TND totals and monthly cumulative lines, as ruled on #77. The
    residual they leave is recorded under Risks.
  - **How the tests prove it:**
    - *Schema allowlist.* Every numeric leaf under `penalties` sits under a key in a closed allowlist:
      `penalty_pct`, `uncapped_pct`, `cap_pct`, `days_late`, `contracts`, `late_contracts`,
      `capped_contracts`, `not_computable`, and the integer params of `heading`. Any other numeric key fails.
      Allowlisted share leaves are then excluded from the value comparison, so a share that happens to equal
      an amount cannot cause a false failure.
    - *String scan.* Every string leaf (including `flags`, `ref`, `state`, `assumption` and the heading
      params), every log message and the Word text are scanned with a number extractor. The extractor
      accepts digit runs with space, no-break space (U+00A0), narrow no-break space (U+202F), `.` and `,`
      separators. It normalizes each run under both decimal-separator readings, and compares the result with
      the forbidden set. That set is held as normalized `Decimal`s, so `9000`, `9000.00` and `9 000,000` match
      alike.
    - *The forbidden set holds non-zero values only*, in every test. Zero penalties exist for on-time
      contracts, and zero is a legitimate count everywhere.
    - *Numeric leaves.* A "numeric leaf" is a JSON number, or a string that parses fully as a `Decimal`.
    - *Integer leaves outside `penalties`* (zone, committee and budget counts) are not compared. This is safe
      for two reasons:
      - Pydantic serializes every `Decimal` field as a string. The test asserts this as a precondition on
        `budget.committed_total`, so a money field cannot hide as a JSON integer without failing that check.
      - Under `penalties`, the allowlist governs every numeric leaf.
  - **Tests:**
    - `app/tests/test_phase_two_confidentiality.py`: `::test_no_money_key_for_any_role`,
      `::test_penalty_numbers_are_only_allowlisted_shares_and_counts`,
      `::test_no_contract_money_in_any_value_or_string`, `::test_building_phase_two_logs_no_money`;
    - `proc_drafts/tests/test_weekly_brief.py`: `::test_fields_and_document_carry_no_contract_penalty_money`,
      `::test_building_the_brief_logs_no_money`;
    - each walker has a **self-test**: it must flag a planted amount in a nested string such as
      `"retard: 9 000,000 TND"` and in a bare Decimal.
- **R2 No model on these paths.** Building the phase 2 response and the weekly brief makes no inference call.
  - The existing `except Exception` blocks would swallow a raising stub (`dashboard_phase2.py:78`,
    `synthesis.py:115`). So the tests use a **recording spy**, not a stub that raises.
  - **The spy runs against the real builders.** The model-call tests do not use the test doubles. They run:
    - the real `synthesis.build_fields`;
    - the real `insights.rassed_phase_two`;
    - the real `proc_or.schedule` (CP-SAT) and the real `proc_or` risk batch;
    - the real `proc_execution` and `proc_rules` calculations.

    They read the platform conftest's synthetic dataset. The only patches are the memory draft store and a
    lowered solver time limit (`insights.dashboard_phase2.OR_SETTINGS`, `synthesis.OR_SETTINGS`).
    `include_risk=True`, so the scheduler really runs.
  - **The spy catches by-name imports.**
    - The spy records the original public functions of `modules.inference.contract` (and of
      `modules.inference.service`, if it exists).
    - It then walks `sys.modules` and replaces every module attribute that `is` one of those originals with a
      recorder. So a `from modules.inference.contract import generate` made at import time is caught as well.
    - The recorder appends to a list and raises. Each test asserts that the list is **empty**, whatever the
      response.
  - **A static check covers the code on the path.** It parses with `ast` every non-test `.py` under
    `modules/proc_or`, `modules/proc_execution`, `modules/proc_drafts` and `modules/proc_rules`, plus
    `modules/insights/dashboard_phase2.py` and `modules/insights/contract.py`. It asserts that none of them
    directly imports `modules.inference`, `modules.agent`, `modules.proc_assistant`, `modules.retrieval`,
    `modules.voice` or `modules.language`, including imports inside function bodies.
    - Every `ast` node is walked.
    - It does not ban transitive imports, because those exist and are not called on this path:
      `insights/contract.py:16` imports `dalila_conversation` constants, and `proc_rules/citations.py:13`
      imports `proc_legal`, which imports `retrieval`. The runtime spy covers calls through them.
  - Tests:
    - `test_phase_two_confidentiality.py::test_phase_two_with_real_builders_never_calls_a_model`;
    - `::test_path_modules_do_not_import_a_model_module`;
    - `test_weekly_brief.py::test_brief_with_real_builders_never_calls_a_model`.
- **R3 Shares, computed once.**
  - `*_pct = (amount / contract value × 100)`, quantized to 0.01 with `ROUND_HALF_UP`, from the `proc_rules`
    figures carried by `PenaltyLine`.
  - `capped` is copied from `PenaltyLine.capped`, never derived by comparing percentages.
  - No literal 5 %, `0.05` or `5/100` appears in `insights`, `proc_drafts/weekly.py` or the web.
  - A line whose contract value is `<= 0` gets no bar and is counted in `not_computable`; no division
    happens. A missing or null value never reaches the chart: `proc_execution` rejects it at load
    (`service.py:112`, `Decimal(str(c["amount_excl_vat"]))`).
  - Tests in `insights/tests/test_dashboard_penalty_exposure.py` (U1).
- **R4 Fail closed on the solver.** The committee load is `computed` only when `solver_status` is in
  `proc_or.contract.SOLVED_STATUSES = frozenset({"OPTIMAL", "FEASIBLE"})`. Any other value, including an
  unexpected string, gives `(None, "unavailable")`. Test
  `insights/tests/test_dashboard_committee_load.py::test_unsolved_status_is_unavailable_not_zero` (U3).
- **R5 No reassurance from missing risk.** The brief writes "Aucun lot critique." only when
  `critical_total == 0` and `uncomputed_total == 0`. Otherwise it writes the count of lots whose risk could
  not be computed, or "—" when a count is missing. Tests in `test_documents.py` (U9).
- **R6 The week follows Tunis.** The brief's week is the Monday-to-Sunday week containing the Africa/Tunis
  calendar date of the run instant. `AS_OF`, when set, only sets the facts date. Tests in
  `test_weekly_brief.py` and `kernel/tests/test_clock.py` (U2, U4).
- **R7 One facts date, everywhere.** The facts date of the brief is `F = settings.as_of or the Tunis date of
  the run`. Every calculation behind the brief uses `F`, and `fields["as_of"] == F`:
  - the risk batch in `synthesis._open_lots`;
  - the committee schedule;
  - the penalty and budget series;
  - the J120 lists.

  Before this change, `_open_lots` started from `as_of=None` (`synthesis.py:106`) and `load_committee` sent no
  date (`dashboard_phase2.py:77`), so both fell back to `get_settings().today()`, the server date.
  Tests:
  - `proc_drafts/tests/test_dg_synthesis.py::test_build_fields_dates_the_risk_batch` (U7);
  - `proc_or/tests/test_service.py::test_schedule_uses_the_request_date` (U8);
  - `insights/tests/test_dashboard_committee_load.py::test_phase_two_passes_its_day_to_the_schedule` (U3);
  - `test_weekly_brief.py::test_facts_date_reaches_every_builder` (U4).

**Penalty chart after the change.**
- Per contract: `ref`, `state`, `days_late`, `penalty_pct`, `uncapped_pct`, `cap_pct`, `capped`, `flags`.
- Chart level:
  - `contracts`: every sample contract, copied from `exposure.contracts`, the figure the heading already uses;
  - `late_contracts`: copied from `exposure.late_contracts`, `days_late > 0` (`proc_execution/service.py:209`);
  - `capped_contracts` and `not_computable`;
  - labels and heading unchanged.
- The wording "en retard" is used only with `late_contracts`, never with `contracts`.
- The penalty chart carries no TND, not even the penalty total, as the #77 ruling says (shares plus counts).

**Budget chart: unchanged.** Q1 was ruled Option A on 2026-11-29. The portfolio TND totals (`committed_total`,
`paid_total`) and the monthly cumulative lines (`committed_cum`, `paid_cum`) stay as ruled on #77. The brief
keeps `committed_total` and `paid_total`.

Rejected: a runtime key-scrubber middleware. It would hide a regression instead of failing a test, and key
names do not catch renamed fields; the allowlist and the string scan do.

## Work units

- **Running tests.** Every unit runs its own tests with the venv provided by the dispatching session
  (`~/.cache/afi-venvs/issue-255-rassed-phase2-followups/bin/python -m pytest ...` from `platform/`), and web
  tests with `npx vitest run <file>` from `web/`.
- **Restrictions.**
  - No unit installs anything.
  - Never run the full suite (memory); run the listed paths.
  - Paths that include `test_store_sql.py` need PostgreSQL: set `DATABASE_URL` to `afi_issue255` on port 5460,
    or deselect them with `-k "not store_sql"`.

### U1: insights, add shares and counts (expand)

- **Module:** `platform/modules/insights`
- **Depends on:** none
- **Files:** `platform/modules/insights/contract.py`, `platform/modules/insights/dashboard_phase2.py`,
  `platform/modules/insights/tests/test_dashboard_penalty_exposure.py`
- **Change:**
  - `PenaltyBar`: add `penalty_pct: Decimal`, `uncapped_pct: Decimal`, `cap_pct: Decimal`. Keep `penalty`,
    `uncapped`, `cap` for now (U6 removes them).
  - `PenaltyExposureChart`: add `contracts: int` (= `exposure.contracts`), `late_contracts: int`
    (= `exposure.late_contracts`) and `not_computable: int`. Keep `total` for now.
  - `penalties_from`:
    - a private `_pct(part: Decimal, whole: Decimal) -> Decimal` returning
      `(part * 100 / whole).quantize(Decimal("0.01"), ROUND_HALF_UP)`;
    - a line whose `line.contract.amount_excl_vat <= 0` gives no bar and increments `not_computable`;
    - `capped` stays `line.capped`; heading logic unchanged; `budget_from` is not touched.
- **Tests (fail before, pass after).** Unit tests build `PenaltyLine` objects directly:
  - `test_dashboard_penalty_exposure.py::test_share_is_penalty_over_contract_value`: value V with penalty p
    gives `penalty_pct == p*100/V`, to 0.01.
  - `::test_cap_share_comes_from_proc_rules_not_a_constant`: set the line's `cap` to an arbitrary value, and
    `cap_pct` follows it.
  - `::test_capped_flag_is_copied_not_derived_from_shares`: a line just below the cap, whose two shares round
    equal, keeps `capped=False`.
  - `::test_cap_boundary_days_49_50_51_shares`: reuse the existing day 49/50/51 fixtures (below, at and above
    the cap); at and above the cap, `penalty_pct == cap_pct`.
  - `::test_zero_value_contract_is_not_computable_no_division`.
  - `::test_late_count_excludes_on_time_contracts`: a portfolio with one late and two on-time or in-progress
    contracts gives `late_contracts == 1` and `contracts == 3`. An all-on-time portfolio gives
    `late_contracts == 0`.
- **Done when:** `pytest modules/insights/tests -q -k "not store_sql"` green and `lint-imports` green.

### U2: kernel, the Africa/Tunis date

- **Module:** `platform/kernel`
- **Depends on:** none
- **Files:** `platform/kernel/clock.py` (new), `platform/kernel/tests/test_clock.py` (new)
- **Change:**
  - `TUNIS = ZoneInfo("Africa/Tunis")`.
  - `def tunis_date(moment: datetime) -> date` returns `moment.astimezone(TUNIS).date()`, and raises
    `ValueError` on a naive datetime.
  - No `AS_OF` involvement: this is the wall clock.
  - Do not refactor the existing private helpers in other modules.
- **Tests:**
  - `test_utc_2259_sunday_is_still_sunday_in_tunis`: `2030-07-07T22:59Z` → 2030-07-07.
  - `test_utc_2300_sunday_is_monday_in_tunis`: `2030-07-07T23:00Z` → 2030-07-08.
  - `test_naive_datetime_is_refused`.
  - `test_as_of_does_not_change_the_tunis_date`: set `AS_OF` through monkeypatched settings; the result is
    unchanged.
- **Done when:** `pytest kernel/tests/test_clock.py -q` green and `lint-imports` green.

### U7: proc_drafts, the synthesis risk batch uses the given date

- **Module:** `platform/modules/proc_drafts`
- **Depends on:** none
- **Files:** `platform/modules/proc_drafts/synthesis.py`, `platform/modules/proc_drafts/tests/test_dg_synthesis.py`
- **Change:**
  - `_open_lots(or_contract, tenders, as_of: date)` starts from the given date instead of `None`
    (`synthesis.py:96, 106`). `build_fields(as_of)` passes its `as_of` (`:189`).
  - `dg_synthesis` already calls `build_fields(get_settings().today())`, so its behaviour is unchanged.
- **Tests:**
  - `test_dg_synthesis.py::test_build_fields_dates_the_risk_batch`: spy on
    `or_contract.lot_risks_and_steps`; every chunk receives the date given to `build_fields`.
  - `::test_risk_date_is_not_the_server_date`: settings `today()` differs from the given date, and the
    spy still sees the given date.
- **Done when:** `pytest modules/proc_drafts/tests/test_dg_synthesis.py -q` green, `lint-imports` green.

### U8: proc_or, the schedule takes a date and names its solved statuses

- **Module:** `platform/modules/proc_or`
- **Depends on:** none
- **Files:** `platform/modules/proc_or/contract.py`, `platform/modules/proc_or/service.py`,
  `platform/modules/proc_or/tests/test_service.py`
- **Change:**
  - `ScheduleRequest.as_of: date | None = None`.
  - `service.schedule` (`service.py:309-310`) builds its context with `build_context(req.settings,
    as_of=req.as_of)`. `None` keeps today's behaviour.
  - Add `SOLVED_STATUSES: frozenset[str] = frozenset({"OPTIMAL", "FEASIBLE"})` next to `ScheduleResult`.
- **Tests:**
  - `test_service.py::test_schedule_uses_the_request_date`: spy on `build_context`, or read `run_info.as_of`,
    with settings `today()` set to another day.
  - `::test_schedule_without_date_keeps_settings_today`.
  - `::test_solved_statuses_are_optimal_and_feasible`.
- **Done when:** `pytest modules/proc_or/tests -q` green, `lint-imports` green.

### U9: proc_drafts, the brief renderer

- **Module:** `platform/modules/proc_drafts`
- **Depends on:** none. It renders field names fixed by this plan and builds its own field dicts in tests.
- **Files:** `platform/modules/proc_drafts/documents.py`, `platform/modules/proc_drafts/tests/test_documents.py`
- **Change** in `_weekly_brief`:
  - Write "Aucun lot critique." only when `critical_total == 0 and uncomputed_total == 0`.
  - When `uncomputed_total` is positive, write the `_dg_synthesis` line ("Risque non calculable (données
    manquantes) : ..." with `_more`).
  - When a count is `None` or missing, write "—", never a reassuring sentence.
  - Penalties line, counts only: "Pénalités de retard (contrats d'exemple, simulé) : L contrat(s) en retard
    sur N, dont M au plafond ; K non calculable(s)." Here L = `penalty_late_contracts`, N =
    `penalty_contracts`, M = `penalty_capped_contracts`, K = `penalty_not_computable`, each through `_dash`.
  - No `_money` call on the penalty line. The budget line (`documents.py:484-487`) is unchanged.
- **Tests:**
  - `test_documents.py::test_no_critical_lot_only_when_all_risks_computed`: `0/0` prints the sentence;
    `0/1`, `0/3` and `None/0` do not.
  - `::test_uncomputed_count_is_written`.
  - `::test_missing_uncomputed_key_writes_dash`.
  - `::test_penalty_line_has_counts_and_no_money`: L and N are distinct in the text, and no `_money`
    formatting appears on that line.
  - Update the existing `blank` variant at `:136`: with `critical_total=None`, the text must no longer contain
    "Aucun lot critique.".
- **Done when:** `pytest modules/proc_drafts/tests/test_documents.py -q` green.

### U3: committee load fails closed and is dated

- **Module:** `platform/modules/insights`
- **Depends on:** U1 (same file `dashboard_phase2.py`), U8 (`ScheduleRequest.as_of`, `SOLVED_STATUSES`)
- **Files:** `platform/modules/insights/dashboard_phase2.py`,
  `platform/modules/insights/tests/test_dashboard_committee_load.py`
- **Change:**
  - `load_committee(include_risk: bool, as_of: date)` sends `ScheduleRequest(settings=settings, as_of=as_of)`.
  - After the solve, if `result.solver_status not in proc_or.SOLVED_STATUSES`, it calls
    `log.warning("committee load not computed: solver status %s", result.solver_status)` and returns
    `(None, "unavailable")`.
  - `rassed_phase_two` passes its `day` (`dashboard_phase2.py:220-224`).
  - `committee_load_from` is unchanged. The web and the brief already render `unavailable`.
- **Tests:**
  - `test_unsolved_status_is_unavailable_not_zero`, parametrized over `INFEASIBLE`, `UNKNOWN`,
    `MODEL_INVALID` and an unexpected string. Each case uses a `session_load` of zero `used`, the shape the
    solver returns.
  - `test_feasible_status_is_computed`.
  - `test_unsolved_status_reaches_phase_two_as_unavailable`: through `rassed_phase_two`, with
    `proc_or.schedule` patched.
  - `test_phase_two_passes_its_day_to_the_schedule`: the patched `schedule` records `request.as_of == day`.
  - Update the existing tests that call `load_committee(...)` with one argument.
- **Done when:** `pytest modules/insights/tests -q -k "not store_sql"` green, `lint-imports` green.

### U4: the weekly brief (Tunis week, one facts date, uncomputed risks, no money)

- **Module:** `platform/modules/proc_drafts` (+ the job test in `platform/app/tests`)
- **Depends on:** U1 (new chart fields), U2 (`kernel.clock`), U7 (dated synthesis), U9 (renderer field
  names)
- **Files:** `platform/modules/proc_drafts/weekly.py`, `platform/modules/proc_drafts/contract.py`,
  `platform/modules/proc_drafts/tests/test_weekly_brief.py`, `platform/app/tests/test_weekly_brief_job.py`
- **Change:**
  - `build_weekly_fields(as_of: date, week_of: date)`:
    - the week bounds come from `week_of`;
    - the facts (`synthesis.build_fields(as_of)`, `rassed_phase_two(..., as_of=as_of)`) come from `as_of`;
    - copy `uncomputed_total` and `uncomputed` from `base`.
  - Replace `penalty_total` with `penalty_contracts` (= `charts.penalties.contracts`), `penalty_late_contracts`
    (= `charts.penalties.late_contracts`) and `penalty_not_computable`; keep `penalty_capped_contracts`.
    `committed_total`, `paid_total` and `budget_undated` stay unchanged.
  - `weekly_brief`:
    - `at = service._now(now)`; `week_of = clock.tunis_date(at)`;
    - `as_of = get_settings().as_of or week_of`;
    - add `uncomputed_total` to `DraftCalculation.output`.
  - `contract.py` `REQUIRED_FIELDS["weekly_brief"]`: add `uncomputed_total`, `uncomputed`, `penalty_contracts`,
    `penalty_late_contracts` and `penalty_not_computable`; remove `penalty_total`.
  - Test doubles:
    - `World` patches settings as `SimpleNamespace(as_of=AS_OF, today=...)` and passes an explicit aware `now`;
    - its fake `base` gains `uncomputed_total` and `uncomputed`;
    - it records the `as_of` passed to `synthesis.build_fields` and `rassed_phase_two`;
    - the job test pins the instant by monkeypatching `modules.proc_drafts.service._now` to a fixed aware
      Monday.
- **Tests:**
  - `test_weekly_brief.py::test_pinned_as_of_does_not_freeze_the_week`: with `AS_OF` pinned, runs on two
    consecutive Mondays give two `week_start`s and two targets, and `fields["as_of"]` stays the pinned date.
  - `::test_week_is_the_tunis_date_not_utc`: `now = 2030-07-07T23:30Z` gives `week_start == 2030-07-08`;
    `22:30Z` gives `2030-07-01`.
  - `::test_facts_date_reaches_every_builder`:
    - with `AS_OF` unset and `now = 2030-07-07T23:30Z`, both builders receive 2030-07-08, and
      `fields["as_of"] == "2030-07-08"`, while settings `today()` returns 2030-07-07;
    - with `AS_OF` set, both receive `AS_OF`.
  - `::test_uncomputed_risks_are_copied`.
  - `::test_late_count_is_late_contracts_not_all_contracts`.
  - `::test_fields_and_document_carry_no_contract_penalty_money`:
    - the R1 string-scanning walker runs over the fields and the `build_docx` text;
    - the forbidden set is every non-zero per-contract `penalty`, `uncapped` and `cap`, read in the test from
      `proc_execution.contract.penalty_lines`;
    - no `penalty_total` key remains;
    - contract values and payments are not forbidden here, because the ruled portfolio budget totals may equal
      them.
  - `::test_building_the_brief_logs_no_money`: `caplog` at DEBUG, with the same scan over every message and
    arg.
  - `::test_brief_with_real_builders_never_calls_a_model`:
    - no `World` doubles: the real `synthesis.build_fields`, the real `rassed_phase_two` and the real
      `proc_or` schedule and risk batch run over the conftest synthetic dataset;
    - the only patches are the memory store, the lowered `OR_SETTINGS` time limits and a fixed `now`;
    - the R2 `sys.modules`-wide recording spy is installed, and its list must be empty;
    - the test also asserts that `committee_load_status` was `computed` or `unavailable` after a real solve, not
      `restricted`, so the scheduler really ran.
  - `test_weekly_brief_job.py::test_job_creates_a_pending_draft`: pinned to a fixed Monday.
- **Done when:** `pytest modules/proc_drafts/tests app/tests/test_weekly_brief_job.py -q -k "not store_sql"`
  green, then `test_store_sql.py` against `afi_issue255`, then `lint-imports` green.

### U10: the phase 2 route test asserts shares, not amounts

- **Module:** `platform/app/tests`
- **Depends on:** U1 (fields exist), U3 (committee behaviour)
- **Files:** `platform/app/tests/test_api_rassed_phase2.py`
- **Change:**
  - Replace the per-contract `penalty`, `uncapped`, `cap` and penalty `total` assertions with `penalty_pct`,
    `cap_pct`, `capped`, `contracts`, `late_contracts` and `not_computable`.
  - Keep the budget total assertions.
  - Add `test_unsolved_schedule_is_unavailable_through_the_route`: with `proc_or.schedule` patched to return
    `UNKNOWN`, the route gives `committee_load` null and status `unavailable`.
- **Done when:** `pytest app/tests/test_api_rassed_phase2.py app/tests/test_access.py -q` green.

### U5: web, draw shares and counts

- **Module:** `web/`
- **Depends on:** U1 (field names)
- **Files:**
  - `web/lib/rassed-phase-two.ts`
  - `web/components/rassed/penalty-chart.tsx`
  - `web/messages/fr.json`, `web/messages/ar.json`
  - `web/tests/penalty-chart.test.tsx`, `web/tests/rassed-phase-two.test.ts`, `web/tests/phase-two-fixture.ts`
  - `web/tests/phase-two-view.test.tsx`, only if the fixture change breaks it
- **Size note:** this is more than five files, but they are one mechanical switch. All of them share the type
  file, the fixture and the catalogues, so splitting would only serialize them.
- **Change:**
  - Types and the penalties parser read `penalty_pct`, `uncapped_pct`, `cap_pct`, `contracts`,
    `late_contracts` and `not_computable`. They no longer require or read `penalty`, `uncapped`, `cap` or the
    penalty `total`, and they stay strict on the new fields.
  - The y axis is "% de la valeur du contrat", scaled to the maximum share (never a fixed 100).
  - The cap mark sits at `cap_pct` from the payload, never at a client constant.
  - Replace `penalties.total` with a counts note in fr and ar: "{late_contracts} en retard sur {contracts}
    contrats d'exemple ; {not_computable} non calculables". Also replace `unitNote` and the column labels.
  - The budget chart, its parser and its messages are unchanged; so are the sample badges.
- **Tests:**
  - `penalty-chart.test.tsx`:
    - `::draws shares and the cap mark from the payload`: a fixture with `cap_pct` not equal to 5 puts the mark
      there;
    - `::shows no TND amount`: the penalty chart's rendered text has no "TND";
    - `::late count is not the contract count`;
    - `::counts not computable contracts`.
  - `rassed-phase-two.test.ts`: `::parser accepts penalties without money fields` and
    `::parser rejects a bar without penalty_pct`.
  - `budget-chart.test.tsx` and `dashboard-messages.test.ts` must stay green unchanged, as regression checks.
- **Done when:** `npx vitest run` on the listed test files and the repo's typecheck script are green in
  `web/`.

### U6: insights, remove the money and prove it (contract)

- **Module:** `platform/modules/insights` + `platform/app/tests`
- **Depends on:**
  - U1 and U3 (same `dashboard_phase2.py`);
  - U4 (the brief no longer reads money);
  - U5 (the web no longer requires money);
  - U10 (the route test no longer asserts money).
- **Files:**
  - `platform/modules/insights/contract.py`, `platform/modules/insights/dashboard_phase2.py`
  - `platform/modules/insights/tests/test_dashboard_penalty_exposure.py`,
    `platform/modules/insights/tests/test_dashboard_phase_two.py`
  - `platform/app/tests/test_phase_two_confidentiality.py` (new)
- **Change:**
  - Delete `PenaltyBar.penalty`, `uncapped`, `cap` and `PenaltyExposureChart.total`, and the code that fills
    them. The budget models are unchanged.
  - Remove the insights test assertions on the deleted fields.
  - `test_dashboard_phase_two.py:50` asserts `charts.penalties.total == exposure.total`. Replace it with
    `contracts == exposure.contracts` and `late_contracts == exposure.late_contracts`, keep the
    `capped_contracts` and bar-order assertions, and grep the file for any other deleted field.
  - No other unit touches this file.
  - The new test file extends the phase 1 `CONFIDENTIAL_KEYS` check to the phase 2 response:
    - it declares `CONFIDENTIAL_KEYS` (the phase 1 set) plus `PER_CONTRACT_MONEY_KEYS`;
    - it holds its own key walker, numeric-leaf allowlist walker and string-scanning number extractor, as
      described under R1;
    - it does not import from `test_api_rassed_dashboard.py`, which stays unchanged per the #77 ruling.
- **Tests (new file, parametrized over every READ_TENDERS role):**
  - `test_no_money_key_for_any_role`:
    - no key anywhere is in `CONFIDENTIAL_KEYS ∪ {amount_excl_vat, penalty, uncapped, cap, paid,
      remaining_to_pay, formula}`;
    - under `penalties`, no key `total` either;
    - the budget keys `committed_total`, `paid_total`, `committed_cum` and `paid_cum` are allowed.
  - `test_penalty_numbers_are_only_allowlisted_shares_and_counts`.
  - `test_no_contract_money_in_any_value_or_string`:
    - under `penalties`: no contract value, payment, penalty, uncapped penalty or cap, as a non-allowlisted
      value or inside any string;
    - everywhere else: no per-contract penalty, uncapped penalty or cap, among string leaves (including
      Decimal strings) and embedded numbers; integer count leaves are skipped, per R1;
    - forbidden values are the **non-zero** figures from `proc_execution.contract.penalty_lines` and
      `list_contracts` at test time;
    - regression case: a compliant response whose penalty lines include zero penalties, and whose zone counts
      include 0, passes.
  - `test_walkers_flag_planted_money`: the self-tests from R1.
  - `test_building_phase_two_logs_no_money`: `caplog` at DEBUG on the root logger during the request, with the
    string scan over every record's message and args. It forbids contract values, payments, penalties,
    uncapped penalties, caps and the response's budget totals.
  - `test_phase_two_with_real_builders_never_calls_a_model`:
    - GET the route as `director_general` (so `include_risk` is true), with neither `tenders.list_tenders` nor
      `proc_or.schedule` patched: the real scheduler runs over the conftest synthetic dataset, with the lowered
      `OR_SETTINGS`;
    - the `sys.modules`-wide recording spy must record nothing;
    - `committee_load_status` must not be `restricted`.
  - `test_path_modules_do_not_import_a_model_module`: the R2 `ast` check, which covers `proc_or`,
    `proc_execution`, `proc_drafts`, `proc_rules`, `insights/dashboard_phase2.py` and `insights/contract.py`.
  - On `0bc08ce`, the key and value tests fail, which proves the tests are real.
- **Done when:** these are green:
  - `pytest modules/insights/tests app/tests/test_api_rassed_phase2.py app/tests/test_phase_two_confidentiality.py
    app/tests/test_api_rassed_dashboard.py app/tests/test_access.py -q -k "not store_sql"`;
  - `lint-imports`;
  - the U4 and U5 commands, re-run.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U7, U8, U9 | No dependency between them. Files are disjoint: U1 is insights contract, dashboard and penalty test; U2 is kernel clock; U7 is proc_drafts synthesis and its test; U8 is proc_or contract, service and test; U9 is proc_drafts documents and its test. All changes are additive, and old fields stay. |
| 2 | U3, U4, U5 | Dependencies: U3 needs U1 and U8; U4 needs U1, U2, U7 and U9; U5 needs U1. Files are disjoint: U3 = insights dashboard and committee test; U4 = proc_drafts weekly, contract, weekly test and job test; U5 = web. |
| 3 | U10 | Needs U1 and U3, both earlier. It is alone because U6 depends on it. |
| 4 | U6 | Needs U1, U3, U4, U5 and U10, all earlier. Removes the money fields once no consumer reads or asserts them. |

Strict rule: every dependency of a unit sits in an earlier wave, never in its own (decision-maker ruling after
round 2).

## Test strategy

The spec is the #77 rulings and R1 to R7 above. Each rule has a named test that fails on `0bc08ce`:

| Rule | Test | Why it fails today |
| --- | --- | --- |
| R1 | The key and value tests | Per-contract amounts are in the response |
| R2 | The real-builder spy and `ast` tests | Already true: they are regression guards. They are proven live because a planted call (a recorder self-test that calls `inference.contract` through a by-name import) is recorded |
| R3 | The share tests | No share field exists |
| R4 | The parametrized solver-status test | `used=0` is reported as computed |
| R5 | The `0/3` document test | "Aucun lot critique." is printed |
| R6 | The pinned-`AS_OF` test | Both Mondays get the same week |
| R7 | The risk-batch, schedule-date and facts-date tests | `None` or no date reaches the builders |

The allowlist and the string scan, not the key list, are the strong checks. Each walker is tested against a
planted amount, so a walker that silently matches nothing fails. Forbidden values are read from
`proc_execution` at test time, so no amount is written into a test.

**Data and database.**
- The listed tests are in-memory: the memory draft store, with `list_tenders` and `proc_or.schedule`
  monkeypatched.
- Penalty and budget data come from the repository's labelled sample contracts, not AFI data. No test needs
  `data/rassed/clean`.
- Two test files need PostgreSQL: `modules/proc_drafts/tests/test_store_sql.py` and
  `modules/insights/tests/test_store_sql.py` (`insights/tests/test_store_sql.py:17` creates migrated
  temporary databases). Run them against `afi_issue255` on port 5460, or deselect them with
  `-k "not store_sql"` in the per-unit commands.

Commands, from `platform/` with the provided venv:

```
pytest modules/insights/tests modules/proc_or/tests modules/proc_drafts/tests kernel/tests/test_clock.py \
  app/tests/test_api_rassed_phase2.py app/tests/test_phase_two_confidentiality.py \
  app/tests/test_api_rassed_dashboard.py app/tests/test_weekly_brief_job.py app/tests/test_access.py -q \
  -k "not store_sql"
DATABASE_URL=<afi_issue255 on 5460> pytest modules/insights/tests/test_store_sql.py \
  modules/proc_drafts/tests/test_store_sql.py -q
lint-imports
```

From `web/`: `npx vitest run tests/penalty-chart.test.tsx tests/budget-chart.test.tsx tests/rassed-phase-two.test.ts
tests/phase-two-view.test.tsx tests/dashboard-messages.test.ts` and the typecheck. Full suites run in CI only.

Manual or browser check: `/fr/rassed` and `/ar/rassed`. The penalty bars should be in %, the cap mark should
be visible, and no TND figure should show in the penalty chart. The budget chart keeps its TND totals.

## Edge cases

- **Contract value.**
  - A value `<= 0` that reaches `penalties_from` gives no bar and is counted not computable; this is unit-tested
    with a constructed `PenaltyLine`.
  - A missing or null value never reaches the chart: `proc_execution` raises at load (`service.py:112`). The
    route's behaviour on a broken sample file is unchanged and out of scope.
  - Whether `proc_rules.late_penalty` accepts a zero amount end to end was not verified. It does not matter
    for the chart, which never divides.
- **Rounding at the cap.** A penalty one millime below the cap may round to the same share as the cap.
  `capped` stays false because it is copied, not compared.
- **Uncapped share above 100 %.** On a long delay `uncapped_pct` can exceed 100 %. The web axis uses the
  maximum of the shares, never a fixed 100.
- **Penalty chart counts.**
  - With no sample contract, the heading is `penalties.empty`, every count is 0, and nothing is divided.
  - With only on-time contracts, `late_contracts == 0` while `contracts > 0`, and the wording never says
    "en retard" for them.
  - With every contract not computable, there are no bars and `not_computable == contracts`.
- **Budget.** Unchanged. The existing tests in `test_dashboard_budget.py` keep the zero-committed and
  payment-on-`as_of` boundaries.
- **Solver.**
  - An unexpected status string is unavailable (R4 fails closed).
  - `FEASIBLE` is a timeout that still found a solution, so it stays computed.
  - A restricted reader still never runs the solver.
- **Tunis date.**
  - The boundary is 23:00 UTC on a Sunday (Tunis is UTC+1 all year).
  - A Celery redelivery in the same Tunis week with the same facts finds the same target, so no second draft
    is created.
- **AS_OF.**
  - With AS_OF pinned in the past, the week is current and the facts are dated AS_OF. The document states
    both dates, through the existing "(situation au …)" line and the week line.
- **Drafts created before this change.**
  - A pending weekly draft stored before the change lacks the new required keys, so `_check_fields` would
    reject an edit of its `observations`. It also still holds the old `penalty_total`.
  - Accepted: the next Monday's draft replaces it. See the open questions.

## Project rules

- **Numbers from code.**
  - Shares, counts, percentages and dates are computed in `insights` and `proc_drafts`.
  - The cap comes from `proc_rules` through `PenaltyLine`.
  - No model writes the brief or a chart heading.
- **Humans decide (BF18).** The brief stays a pending draft and is never sent. Nothing is approved, notified
  or paid.
- **Data protection.**
  - R1 and R2 are the proof that no per-contract money reaches a response, a log or a model on these paths.
  - No confidential data (offers, estimates, bidder names) is added. Sample data stays labelled
    "simulé / contrats d'exemple".
  - No inference call is added, so the "every model call goes through `inference`" rule is not touched.
- **Labels.**
  - The cap is a legal rule (decree, through `proc_rules`).
  - "Unavailable" and "not computable" are platform facts.
  - Nothing is labelled as a recommendation.
- **Languages.**
  - Web strings are in fr and ar (RTL).
  - The brief stays French, as today (it has no Arabic variant, and adding one is out of scope).
- **Module boundaries.**
  - `insights` imports `proc_or.contract.SOLVED_STATUSES` through the contract.
  - `proc_drafts` imports `kernel.clock` (kernel is shared).
  - `lint-imports` gates every unit.
- **No issue numbers in code or comments.**

## Interaction surface

- **`PenaltyBar` / `PenaltyExposureChart` / `BudgetPoint` / `BudgetSeries`:**
  - consumers are `proc_drafts/weekly.py:75-79` (U4), `web/lib/rassed-phase-two.ts` and the two chart
    components (U5), and insights and app tests (U1, U6);
  - `proc_drafts` reads the charts only through `insights.contract.rassed_phase_two`.
- **`proc_or.contract`:** one added constant, plus `ScheduleRequest.as_of`, which is optional and defaults to
  `None`, so other callers (what-if, the scheduler routes) are unaffected. `solver_status` is unchanged for
  every other consumer
  (`proc_or/tests/test_service.py:74`, `test_missing_dates.py:90`).
- **Routes:**
  - `GET /dashboard/rassed/phase-two` (shape change, same access).
  - `GET /drafts/{id}` and `/drafts/{id}/document` serve the new brief fields.
  - The route and access matrix are unchanged (`test_access.py`).
- **Tables:** none. Draft `fields` are JSON (`proc_drafts_0006` only widened the kind check), so no migration.
- **Jobs:** `proc_drafts.weekly_brief` (`app/worker.py:245-256`) keeps its signature; the date is decided
  inside `weekly_brief`.
- **Screens:** the Rassed dashboard phase 2 section (`/fr/rassed`, `/ar/rassed`). The drafts screen is
  unchanged (`web/lib/drafts.ts:31`, editable field is still `observations`).
- **Out of this path, but carrying per-contract money:**
  - `GET /execution/penalties` and `/execution/exposure` (`access.py:~110`, `READ_TENDERS` + `legal_admin`)
    serve per-contract penalties by design: they are the penalty calculator.
  - The penalty-letter draft (`documents.py:129-135`) prints the contract amount by design.
  - `proc_assistant/tools.py:646-680` formats a per-contract penalty into agent facts. The inference gate
    pseudonymises amounts for outside models, but this was not traced.
  - These are not changed here; see the open questions.

## Risks and open questions

- **Q1, resolved: Option A, ruled by the coordinator on 2026-11-29.**
  - Per-contract penalty money goes: shares plus counts, and no penalty TND total.
  - The budget portfolio TND totals and monthly cumulative lines stay, as ruled on #77.
- **Accepted residual (recorded per the ruling).**
  - With a single started contract, the portfolio committed total equals that contract's value.
  - A monthly step of the cumulative lines equals one contract's value when only one contract starts that
    month, and one payment's amount when only one payment falls in it.
  - Accepted because the audience may see contract values. The guarantees of this plan are about logs, models,
    and the per-contract penalty series.
  - Factual note for the decision-maker: the route is served to every `READ_TENDERS` role
    (`access.py:17`, `:122`), not only `director_general` and `finance`. The roles are
    `procurement_officer`, `committee_secretariat`, `evaluation_member`, `technical`, `finance` and
    `director_general`. The residual reaches all of them. Narrowing the route's access is not in this plan;
    say so if it should be.
- Non-blocking:
  - Pending weekly drafts created before this change keep their old `penalty_total`, and cannot have their
    observations edited.
  - Assumption: there are none worth keeping. The next Monday creates a fresh one, and the decision-maker
    may reject the old ones.
  - Say so if an old draft must be migrated.
- Follow-ups: see Out of scope (one issue to file).
- Open blocker issues: none (#240 and #253 are merged).

## Verification

1. Gates: the pytest and vitest commands above, `lint-imports`, and the web typecheck.
2. Real path, with `docker compose up` and a `director_general` login:
   - `/fr/rassed`: penalty bars in %, the cap mark from the payload, a counts note, no TND in the penalty
     chart.
   - `/ar/rassed`: mirrored, all strings translated.
   - `curl` the phase-two route as `finance`: `penalties` has no money key; the budget totals are present.
3. Brief:
   - `celery -A app.worker call proc_drafts.weekly_brief` with `AS_OF` pinned, then again with the clock moved
     a week: two drafts, two weeks, both stating the pinned facts date.
   - Open the Word file: the penalty line has counts only (the budget line keeps its totals), and the
     uncomputed lots line is present when risks are missing.
4. Regression signal after merge: `test_phase_two_confidentiality.py` going red, or a "TND" string
   appearing in the penalty chart.

## Out of scope

- Item 4: done by PR #253.
- **Follow-up issue to file** (by the dispatching session, after this plan). It covers:
  - three paths that carry per-contract money and were found during exploration:
    - `GET /execution/penalties` and `GET /execution/exposure` (`access.py:~110`, `READ_TENDERS` +
      `legal_admin`);
    - the penalty-letter draft (`proc_drafts/documents.py:129-135`, which prints the contract amount, cap and
      penalty);
    - the `proc_assistant` `execution_status` tool (`proc_assistant/tools.py:646-680`), which formats a
      per-contract penalty into agent facts that may reach a model through `modules/agent/graph.py`;
  - `dg_synthesis`'s frozen date (`proc_drafts/synthesis.py:240`, `get_settings().today()`), the same
    pattern as item 3.
- An Arabic weekly brief.
- Refactoring the private Tunis helpers in other modules.
- Narrowing the phase 2 route's access.
- Sending the brief (BF18).

## Design review

Codex round 1, 2026-11-29 (`gpt-6.1-sol`, effort `max`).
- Audit verdict: SOUND WITH FIXES.
- Red team verdict: SOUND WITH FIXES.
- Every finding was judged against the code at `0bc08ce`.

| # | Raised by | Finding | Severity | Ruling | What changed |
| --- | --- | --- | --- | --- | --- |
| 1 | Audit, red team | The facts date stops at the facade. `_open_lots` starts with `as_of=None` (`synthesis.py:106`), and `load_committee` sends no date (`dashboard_phase2.py:77`). Both fall back to `get_settings().today()`, the server date. | major | Accepted (verified) | New rule R7. New U7 dates the synthesis risk batch. New U8 adds `ScheduleRequest.as_of`. U3 passes `day`. U4's `test_facts_date_reaches_every_builder` records the dates its doubles receive. |
| 2 | Audit, red team | `exposure.contracts` counts every line, not only late ones (`proc_execution/service.py:209` has `late_contracts`). The "en retard" wording was wrong. | major | Accepted (verified) | Added `late_contracts` to the chart, the brief (`penalty_late_contracts`) and the web. "En retard" is used only with it. Tests are in U1, U4, U5 and U9. |
| 3 | Audit, red team | A stub that raises can be swallowed by `except Exception` (`dashboard_phase2.py:78`, `synthesis.py:115`), so the no-model tests could pass on a violation. | major | Accepted, top priority | R2 now uses a recording spy whose list must be empty. An `ast` test forbids `modules.inference`, `modules.agent` and `modules.proc_assistant` imports in insights, proc_drafts and proc_execution, which also catches by-name imports. |
| 4 | Audit, red team | The value walker only checks whole-Decimal leaves. Money embedded or formatted in a string (for example in `flags`) escapes, and a legitimate share can collide with an amount. | major | Accepted, top priority | R1 now uses a closed numeric-key allowlist under `penalties`, plus a number extractor on every string leaf, log message and the Word text (space, no-break space, narrow no-break space, `.` and `,` separators, both decimal readings). Allowlisted shares are excluded from the value comparison. Each walker gets a planted-amount self-test. |
| 5 | Red team | A missing contract value never reaches `penalties_from`: `proc_execution` converts it at load (`service.py:112`). | major | Accepted (verified) | The missing-value test was dropped. R3 and the edge cases now say a value `<= 0` is not computable, and that a missing value is rejected at load. A broken sample file is out of scope. |
| 6 | Audit | U4 (6 files) and U6 (6 files) exceed the touch target without saying so. | minor | Accepted | U4 was split into U4 (4 files) and U9 (the renderer, 2 files, wave 1). The route test moved from U6 to U10, leaving U6 with 4 files. U5 keeps its acknowledged mechanical size. |
| 7 | Audit | `insights/tests/test_store_sql.py` also needs PostgreSQL, and the insights commands include it. | minor | Accepted (verified) | Per-unit commands use `-k "not store_sql"`. The test strategy names both SQL files and runs them against `afi_issue255`. |

Rejected: none.

Not re-audited: the new units U7, U8, U9 and U10 come from the fixes above. Their files are disjoint within each
wave (see Dispatch waves).

### Decision-maker ruling after round 1 (2026-11-29)

- U10 moves to wave 3, next to U6: a unit never shares a wave with a unit it depends on (U10 needs U3). U6 and U10
  share no file. Waves are now: 1 = U1, U2, U7, U8, U9; 2 = U3, U4, U5; 3 = U10, U6.

### Codex round 2 (final), 2026-11-29

- **Verdicts:**
  - Red team: SOUND WITH FIXES.
  - Audit: died on a network timeout. Its last partial message raised the same two model-proof points.
  - Decision-maker: ruled on the waves.
- **No round 3.** The plan goes to build after this section.

| # | Raised by | Finding | Severity | Ruling | What changed |
| --- | --- | --- | --- | --- | --- |
| 8 | Red team, audit (partial) | The model proof skips the real builders. The weekly doubles replace synthesis and phase two (`test_weekly_brief.py:76`), the route tests patch the scheduler, and the `ast` scan excluded `proc_or`. A model call inside the real scheduler would escape both. | major | Accepted, top priority | The R2 tests now run the real `synthesis.build_fields`, `rassed_phase_two`, `proc_or` schedule and risk batch, and the `proc_execution` and `proc_rules` calculations, over the conftest synthetic dataset. Only the store, the solver time limit and `now` are patched, and they assert that the scheduler ran. The spy now replaces by identity across `sys.modules`, so by-name imports are caught too. The `ast` scan now covers `proc_or`, `proc_execution`, `proc_drafts`, `proc_rules`, `insights/dashboard_phase2.py` and `insights/contract.py`, and also bans `retrieval`, `voice` and `language`. |
| 9 | Red team | The walker rejects legitimate zeros: zero penalties exist and zone counts can be 0. | major | Accepted | The forbidden set is non-zero in every test. Integer count leaves outside `penalties` are skipped; under `penalties` the allowlist governs. A precondition asserts that Decimals serialize as strings. A regression case shows a compliant response with zeros passes. |
| 10 | Red team | U6 missed a consumer of a deleted field: `test_dashboard_phase_two.py:50` asserts `penalties.total`. | major | Accepted, checked | The file is added to U6's Files, with the replacement assertions. |
| 11 | Red team, decision-maker | U10 shared a wave with U6, which depends on it. | major | Accepted | Waves are now 1 = U1, U2, U7, U8, U9; 2 = U3, U4, U5; 3 = U10; 4 = U6. |

**Rejected in part (item 8):** banning model modules from the whole transitive import closure. A static
closure computed at `0bc08ce` already reaches `modules.inference`, through two chains that are not called on
these paths:
- `insights.contract` → `dalila_conversation` (constants);
- `proc_rules.citations` → `proc_legal` → `retrieval`.

Such a ban would fail on unrelated code, so it would prove nothing. The direct-import scan plus the runtime spy
over the real builders is the proof.

**Fallback.** If the conftest dataset does not supply open lots for the real-builder tests, patch only
`proc_contracts.contract.list_tenders` and `list_plan` with synthetic lots described by shape. Never patch a
builder.
