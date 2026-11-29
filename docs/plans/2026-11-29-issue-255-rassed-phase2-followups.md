# Rassed phase 2 follow-ups: no contract money on the dashboard, unsolved schedule, uncomputed risks, Tunis week

- **Issue:** #255 (follow-up of PR #240 / issue #77)
- **Status:** Draft, awaiting audit
- **Kind / product:** features · rassed (bug)
- **Base:** `origin/main` at `0bc08ce` (merge of PR #253)
- **Branch / worktree:** `issue-255-rassed-phase2-followups`,
  `/mnt/c/Users/yager/Desktop/projects/hackathons/AFI-wt/issue-255-rassed-phase2-followups`
- **Modules touched:** `platform/modules/insights`, `platform/modules/proc_or` (one constant),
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

1. **Wave 1 adds** the safe shapes next to the old ones: per-contract shares and counts on the penalty chart,
   and a kernel helper for the Tunis date.
2. **Wave 2 switches** every consumer to them: the brief, the web, plus the solver-status fix.
3. **Wave 3 removes** the money fields and lands the proof tests on the route.

Rules this plan guarantees, each with the test that fails if it is broken:

- **R1 No per-contract penalty money.** Three things are checked, for every role allowed to read the route.
  Tests: `app/tests/test_phase_two_confidentiality.py::test_no_money_key_for_any_role`,
  `::test_penalty_series_carries_no_contract_money`, `::test_building_phase_two_logs_no_money`,
  `proc_drafts/tests/test_weekly_brief.py::test_fields_and_document_carry_no_contract_penalty_money`,
  `::test_building_the_brief_logs_no_money`.
  - **The penalty series** (`penalties` in the `/dashboard/rassed/phase-two` response) carries no money figure
    of a single sample contract under any key or in any string: no contract value, payment, penalty due,
    uncapped penalty or cap.
  - **The rest of the response, the weekly brief's stored fields and its Word document** carry no penalty
    due, uncapped penalty or cap of a single contract.
  - **No log record** emitted while building the response or the brief carries any of those contract figures.
  - Allowed: the budget chart's portfolio TND totals and monthly cumulative lines, as ruled on #77. The residual
    they leave is recorded under Risks.
- **R2 No model on these paths.** Building the phase 2 response and the weekly brief makes no inference call.
  Tests: `test_phase_two_confidentiality.py::test_phase_two_never_calls_a_model`,
  `test_weekly_brief.py::test_brief_never_calls_a_model` (every public function of
  `modules.inference.contract` replaced by one that raises).
- **R3 Shares, computed once.** `*_pct = (amount / contract value × 100)` quantized to 0.01, `ROUND_HALF_UP`,
  from the `proc_rules` figures carried by `PenaltyLine`; `capped` is copied from `PenaltyLine.capped`, never
  derived by comparing percentages; no literal 5 %, `0.05` or `5/100` in `insights`, `proc_drafts/weekly.py`
  or the web. A contract whose value is `None` or `<= 0` gets no bar and is counted in `not_computable`; no
  division happens. Tests in `insights/tests/test_dashboard_penalty_exposure.py` (U1).
- **R4 Fail closed on the solver.** The committee load is `computed` only when `solver_status` is in
  `proc_or.contract.SOLVED_STATUSES = frozenset({"OPTIMAL", "FEASIBLE"})`; any other value, including an
  unexpected string, gives `(None, "unavailable")`. Test
  `insights/tests/test_dashboard_committee_load.py::test_unsolved_status_is_unavailable_not_zero` (U3).
- **R5 No reassurance from missing risk.** The brief writes "Aucun lot critique." only when
  `critical_total == 0` and `uncomputed_total == 0`. Otherwise it writes the count of lots whose risk could
  not be computed, or "—" when the count itself is missing. Tests in `test_documents.py` (U4).
- **R6 The week follows Tunis.** The brief's week is the Monday-to-Sunday week containing the Africa/Tunis
  calendar date of the run instant. `AS_OF`, when set, only sets `fields["as_of"]` (the facts' date, stated in
  the document); when unset, the facts' date is that Tunis date. Tests in `test_weekly_brief.py` and
  `kernel/tests/test_clock.py` (U2, U4).

**Penalty chart after the change** (per contract): `ref`, `state`, `days_late`, `penalty_pct`,
`uncapped_pct`, `cap_pct`, `capped`, `flags`. Chart level: `contracts` (copied from `exposure.contracts`, the
figure the heading already uses), `capped_contracts`, `not_computable`, labels and heading unchanged. The
penalty chart carries no TND, not even the penalty total, as the #77 ruling says (shares plus counts). One
late contract plus its share would also give back its penalty.

**Budget chart: unchanged.** Q1 was ruled Option A on 2026-11-29. The portfolio TND totals
(`committed_total`, `paid_total`) and the monthly cumulative lines (`committed_cum`, `paid_cum`) stay as ruled
on #77. The brief keeps `committed_total` and `paid_total`.

Rejected: a runtime key-scrubber middleware. It would hide a regression instead of failing a test, and key
names do not catch renamed fields; the value-walk test does.

## Work units

Every unit runs its own tests with the venv provided by the dispatching session
(`~/.cache/afi-venvs/issue-255-rassed-phase2-followups/bin/python -m pytest ...` from `platform/`; web with
`npm test` / `npx vitest run <file>` from `web/`). No unit installs anything. Never run the full suite (memory);
run the listed paths.

### U1: insights, add shares and counts (expand)

- **Module:** `platform/modules/insights`
- **Depends on:** none
- **Files:** `platform/modules/insights/contract.py`, `platform/modules/insights/dashboard_phase2.py`,
  `platform/modules/insights/tests/test_dashboard_penalty_exposure.py`
- **Change:**
  - `PenaltyBar`: add `penalty_pct: Decimal`, `uncapped_pct: Decimal`, `cap_pct: Decimal`. Keep `penalty`,
    `uncapped`, `cap` for now (U6 removes them).
  - `PenaltyExposureChart`: add `contracts: int` (= `exposure.contracts`) and `not_computable: int`. Keep
    `total` for now.
  - `penalties_from`: a private `_pct(part: Decimal, whole: Decimal) -> Decimal` returning
    `(part * 100 / whole).quantize(Decimal("0.01"), ROUND_HALF_UP)`. A line whose
    `line.contract.amount_excl_vat` is `None` or `<= 0` gives no bar and increments `not_computable`.
    `capped` stays `line.capped`. Heading logic unchanged. `budget_from` is not touched.
- **Tests (fail before, pass after):**
  - `test_dashboard_penalty_exposure.py::test_share_is_penalty_over_contract_value` (a contract of value V
    with penalty p gives `penalty_pct == p*100/V` to 0.01),
  - `::test_cap_share_comes_from_proc_rules_not_a_constant` (patch the line's `cap` to an arbitrary value;
    `cap_pct` follows it),
  - `::test_capped_flag_is_copied_not_derived_from_shares` (a line just below the cap whose two shares round
    equal keeps `capped=False`),
  - `::test_cap_boundary_days_49_50_51_shares` (reuse the existing day 49/50/51 fixtures: below, at, above the
    cap; at and above `penalty_pct == cap_pct`),
  - `::test_zero_value_contract_is_not_computable_no_division` and `::test_missing_value_is_not_computable`,
  - `::test_contracts_count_copied_from_exposure`.
- **Done when:** `pytest modules/insights/tests -q` green and `lint-imports` green.

### U2: kernel, the Africa/Tunis date

- **Module:** `platform/kernel`
- **Depends on:** none
- **Files:** `platform/kernel/clock.py` (new), `platform/kernel/tests/test_clock.py` (new)
- **Change:** `TUNIS = ZoneInfo("Africa/Tunis")`; `def tunis_date(moment: datetime) -> date` returns
  `moment.astimezone(TUNIS).date()` and raises `ValueError` on a naive datetime. No `AS_OF` involvement: this
  is the wall clock. Do not refactor the existing private helpers in other modules.
- **Tests:** `test_utc_2259_sunday_is_still_sunday_in_tunis` (`2030-07-07T22:59Z` → 2030-07-07),
  `test_utc_2300_sunday_is_monday_in_tunis` (`2030-07-07T23:00Z` → 2030-07-08),
  `test_naive_datetime_is_refused`, `test_as_of_does_not_change_the_tunis_date` (set `AS_OF` via
  monkeypatched settings; result unchanged).
- **Done when:** `pytest kernel/tests/test_clock.py -q` green and `lint-imports` green.

### U3: committee load fails closed on an unsolved schedule

- **Module:** `platform/modules/insights` (+ one constant in `platform/modules/proc_or`)
- **Depends on:** U1 (same file `dashboard_phase2.py`)
- **Files:** `platform/modules/proc_or/contract.py`, `platform/modules/insights/dashboard_phase2.py`,
  `platform/modules/insights/tests/test_dashboard_committee_load.py`
- **Change:** add `SOLVED_STATUSES: frozenset[str] = frozenset({"OPTIMAL", "FEASIBLE"})` next to
  `ScheduleResult` in `proc_or/contract.py`. In `load_committee`, after the solve, if
  `result.solver_status not in SOLVED_STATUSES`: `log.warning("committee load not computed: solver status
  %s", result.solver_status)` and return `(None, "unavailable")`. `committee_load_from` is unchanged. No
  change to web or brief (both already render `unavailable`).
- **Tests:** `test_unsolved_status_is_unavailable_not_zero` parametrized over `INFEASIBLE`, `UNKNOWN`,
  `MODEL_INVALID` and an unexpected string, each with a `session_load` of zero `used` (the shape the solver
  returns); `test_feasible_status_is_computed`; `test_unsolved_status_reaches_phase_two_as_unavailable`
  (through `rassed_phase_two`, `proc_or.schedule` patched: `committee_load is None`,
  `committee_load_status == "unavailable"`).
- **Done when:** `pytest modules/insights/tests modules/proc_or/tests -q` green, `lint-imports` green.

### U4: the weekly brief (Tunis week, uncomputed risks, no money)

- **Module:** `platform/modules/proc_drafts` (+ the job test in `platform/app/tests`)
- **Depends on:** U1 (new chart fields), U2 (`kernel.clock`)
- **Files:** `platform/modules/proc_drafts/weekly.py`, `platform/modules/proc_drafts/contract.py`,
  `platform/modules/proc_drafts/documents.py`, `platform/modules/proc_drafts/tests/test_weekly_brief.py`,
  `platform/modules/proc_drafts/tests/test_documents.py`, `platform/app/tests/test_weekly_brief_job.py`
- **Change:**
  - `build_weekly_fields(as_of: date, week_of: date)`: the week bounds come from `week_of`; the facts
    (`synthesis.build_fields`, `rassed_phase_two`) from `as_of`. Copy `uncomputed_total` and `uncomputed`
    from `base`.
  - Replace `penalty_total` by `penalty_contracts` (= `charts.penalties.contracts`) and
    `penalty_not_computable`; keep `penalty_capped_contracts`. Keep `committed_total`, `paid_total` and
    `budget_undated` unchanged (portfolio totals, ruled allowed).
  - `weekly_brief`: `at = service._now(now)`; `week_of = clock.tunis_date(at)`;
    `as_of = get_settings().as_of or week_of`. Add `uncomputed_total` to `DraftCalculation.output`.
  - `contract.py` `REQUIRED_FIELDS["weekly_brief"]`: add `uncomputed_total`, `uncomputed`,
    `penalty_contracts`, `penalty_not_computable`; remove `penalty_total`.
  - `documents.py` `_weekly_brief`:
    - write "Aucun lot critique." only when `critical_total == 0 and uncomputed_total == 0`;
    - when `uncomputed_total` is positive, write the `_dg_synthesis` line ("Risque non calculable (données
      manquantes) : ..." with `_more`);
    - when a count is `None` or missing, write "—", never a reassuring sentence.
    - Penalties line: counts only, e.g. "Pénalités de retard (contrats d'exemple, simulé) : N contrat(s) en
      retard, dont M au plafond ; K non calculable(s)." No `_money` call remains on the penalty line.
    - The budget line (`documents.py:484-487`) is unchanged.
  - Test doubles: `World` in `test_weekly_brief.py` patches settings as `SimpleNamespace(as_of=AS_OF,
    today=...)`, passes an explicit aware `now`, and its fake `base` gains `uncomputed_total`/`uncomputed`. The
    job test pins the instant by monkeypatching `modules.proc_drafts.service._now` to a fixed aware Monday, so
    it no longer depends on the real date.
- **Tests:**
  - `test_weekly_brief.py`:
    - `::test_pinned_as_of_does_not_freeze_the_week`: AS_OF pinned, runs on two consecutive Mondays give two
      different `week_start` and targets, and `fields["as_of"]` stays the pinned date.
    - `::test_week_is_the_tunis_date_not_utc`: `now = 2030-07-07T23:30Z` gives `week_start == 2030-07-08`;
      `now = 2030-07-07T22:30Z` gives `2030-07-01`.
    - `::test_as_of_unset_uses_the_tunis_date_for_facts`.
    - `::test_uncomputed_risks_are_copied`.
    - `::test_fields_and_document_carry_no_contract_penalty_money`:
      - a value walk over the fields and the `build_docx` text;
      - the forbidden values are every non-zero per-contract `penalty`, `uncapped` and `cap` of the sample
        contracts, read in the test from `proc_execution.contract.penalty_lines`;
      - contract values and payments are not forbidden here, because the portfolio budget totals may equal
        them when only one contract counts;
      - there is no `penalty_total` key.
    - `::test_building_the_brief_logs_no_money` (`caplog` at DEBUG).
    - `::test_brief_never_calls_a_model`.
  - `test_documents.py`:
    - `::test_no_critical_lot_only_when_all_risks_computed`: `0/0` prints the sentence; `0/1`, `0/3` and
      `None/0` do not.
    - `::test_uncomputed_count_is_written`.
    - `::test_missing_uncomputed_key_writes_dash`.
    - Update the existing `blank` variant at `:136`: with `critical_total=None` it must no longer contain "Aucun
      lot critique.".
  - `test_weekly_brief_job.py::test_job_creates_a_pending_draft` pinned to a fixed Monday.
- **Done when:** `pytest modules/proc_drafts/tests app/tests/test_weekly_brief_job.py kernel/tests/test_clock.py
  -q` green (`test_store_sql.py` needs the database: run it with `DATABASE_URL` pointing at `afi_issue255`),
  `lint-imports` green.

### U5: web, draw shares and counts

- **Module:** `web/`
- **Depends on:** U1 (field names)
- **Files:**
  - `web/lib/rassed-phase-two.ts`
  - `web/components/rassed/penalty-chart.tsx`
  - `web/messages/fr.json`, `web/messages/ar.json`
  - `web/tests/penalty-chart.test.tsx`, `web/tests/rassed-phase-two.test.ts`, `web/tests/phase-two-fixture.ts`,
    `web/tests/phase-two-view.test.tsx` (only if the fixture change breaks it)
- **Size note:** this is more than five files, but they are one mechanical switch. All of them share the type
  file, the fixture and the catalogues, so splitting would only serialize them.
- **Change:**
  - Types and the penalties parser read `penalty_pct`, `uncapped_pct`, `cap_pct`, `contracts` and
    `not_computable`. They no longer require or read `penalty`, `uncapped`, `cap` or the penalty `total`, and
    stay strict on the new fields.
  - The penalty chart's y axis is "% de la valeur du contrat". The cap mark sits at `cap_pct` from the payload,
    never at a client constant. Replace `penalties.total` with a counts note ("{contracts} contrats en
    retard ; {not_computable} non calculables"), and replace `unitNote` and the column labels, in fr and ar.
  - The budget chart, its parser and its messages are unchanged.
  - Sample badges unchanged.
- **Tests:**
  - `penalty-chart.test.tsx`:
    - `::draws shares and the cap mark from the payload` (a fixture with `cap_pct` not equal to 5 puts the mark there),
    - `::shows no TND amount` (the penalty chart's rendered text has no "TND"),
    - `::counts not computable contracts`.
  - `rassed-phase-two.test.ts`: `::parser accepts penalties without money fields`,
    `::parser rejects a bar without penalty_pct`.
  - `budget-chart.test.tsx` and `dashboard-messages.test.ts` stay green unchanged (regression only).
- **Done when:** `npx vitest run` on the listed test files, and `npm run typecheck` (or the repo's `tsc`
  script), green in `web/`.

### U6: insights, remove the money and prove it (contract)

- **Module:** `platform/modules/insights` + `platform/app/tests`
- **Depends on:** U1, U3 (same `dashboard_phase2.py`), U4 (brief no longer reads money), U5 (web no longer
  requires money)
- **Files:**
  - `platform/modules/insights/contract.py`, `platform/modules/insights/dashboard_phase2.py`
  - `platform/modules/insights/tests/test_dashboard_penalty_exposure.py`,
    `platform/modules/insights/tests/test_dashboard_phase_two.py`
  - `platform/app/tests/test_api_rassed_phase2.py`, `platform/app/tests/test_phase_two_confidentiality.py` (new)
- **Change:**
  - Delete `PenaltyBar.penalty`, `uncapped`, `cap` and `PenaltyExposureChart.total`. The budget models stay
    unchanged.
  - Remove the code that fills them, and every test assertion on them. `test_api_rassed_phase2.py` asserts
    shares and counts instead of penalty amounts; its budget total assertions stay.
  - The new test file extends the phase 1 `CONFIDENTIAL_KEYS` check to the phase 2 response:
    - it declares `CONFIDENTIAL_KEYS` (the phase 1 set) plus `PER_CONTRACT_MONEY_KEYS`;
    - it has its own recursive key walker and value walker;
    - it does not import from `test_api_rassed_dashboard.py`, which stays unchanged per the #77 ruling.
- **Tests (new file, each parametrized over every READ_TENDERS role):**
  - `test_no_money_key_for_any_role`: no key anywhere in the body is in `CONFIDENTIAL_KEYS ∪ {amount_excl_vat,
    penalty, uncapped, cap, paid, remaining_to_pay, formula}`. Under `penalties`, the key `total` is absent too.
    The budget keys `committed_total`, `paid_total`, `committed_cum` and `paid_cum` are allowed (ruled
    portfolio totals).
  - `test_penalty_series_carries_no_contract_money`:
    - under `penalties`, every string or number leaf that parses as a Decimal is compared with every non-zero
      contract value, payment, penalty, uncapped penalty and cap of the sample contracts;
    - in the whole body, no leaf equals a non-zero per-contract penalty, uncapped penalty or cap;
    - the values are computed in the test from `proc_execution.contract.penalty_lines` and `list_contracts`.
  - `test_building_phase_two_logs_no_money`: `caplog` at DEBUG on the root logger during the request. No
    record's formatted message or args contains a contract value, payment, penalty, uncapped penalty, cap, or
    the response's budget totals.
  - `test_phase_two_never_calls_a_model`: every public function defined in `modules.inference.contract` is
    patched to raise, and the request still returns 200.
  - On `0bc08ce` the first two fail, which proves the test is real.
- **Done when:** `pytest modules/insights/tests app/tests/test_api_rassed_phase2.py
  app/tests/test_phase_two_confidentiality.py app/tests/test_api_rassed_dashboard.py app/tests/test_access.py
  -q` green, `lint-imports` green, plus the U4 and U5 test commands re-run green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency; `insights` vs `kernel`, no shared file. Additive only: old fields stay, the suite stays green |
| 2 | U3, U4, U5 | U3 needs U1 (same `dashboard_phase2.py`); U4 needs U1's fields and U2's clock; U5 needs U1's fields. Files are disjoint: U3 = proc_or contract + insights dashboard + committee test; U4 = proc_drafts + job test; U5 = web |
| 3 | U6 | Removes the money fields once no consumer reads them; touches `insights/contract.py`, `dashboard_phase2.py` (after U1, U3) and app tests (disjoint from U4's job test) |

## Test strategy

The spec is the #77 rulings and R1 to R6 above. Each rule has a named test that fails on `0bc08ce`:

- R1: the value-walk test, because per-contract amounts are in the response today.
- R4: the parametrized solver-status test, because `used=0` is reported as computed today.
- R5: the `0/3` document test, because "Aucun lot critique." is printed today.
- R6: the pinned-AS_OF test, because both Mondays get the same week today.

The value walk, not the key list, is the strong check, because it catches a renamed field. It reads the
forbidden values from `proc_execution` at test time, so no amount is written into the test.

All tests listed are in-memory (memory draft store, monkeypatched `list_tenders` and `proc_or.schedule`). The
penalty and budget data come from the repository's labelled sample contracts, not AFI data. Only
`proc_drafts/tests/test_store_sql.py` needs PostgreSQL (`afi_issue255` on port 5460). No test needs
`data/rassed/clean`.

Commands, from `platform/` with the provided venv:

```
pytest modules/insights/tests modules/proc_or/tests modules/proc_drafts/tests kernel/tests/test_clock.py \
  app/tests/test_api_rassed_phase2.py app/tests/test_phase_two_confidentiality.py \
  app/tests/test_api_rassed_dashboard.py app/tests/test_weekly_brief_job.py app/tests/test_access.py -q
lint-imports
```

From `web/`: `npx vitest run tests/penalty-chart.test.tsx tests/budget-chart.test.tsx tests/rassed-phase-two.test.ts
tests/phase-two-view.test.tsx tests/dashboard-messages.test.ts` and the typecheck. Full suites run in CI only.

Manual or browser check: `/fr/rassed` and `/ar/rassed`. The penalty bars should be in %, the cap mark should
be visible, and no TND figure should show in the penalty chart. The budget chart keeps its TND totals.

## Edge cases

- **Contract value.** A zero or missing value gives no bar and is counted not computable. A negative value
  cannot pass `proc_rules`, but is treated as not computable anyway.
- **Rounding at the cap.** A penalty one millime below the cap may round to the same share as the cap.
  `capped` stays false because it is copied, not compared.
- **Uncapped share above 100 %.** On a long delay `uncapped_pct` can exceed 100 %. The web axis uses the
  maximum of the shares, never a fixed 100.
- **Penalty chart counts.** With no late contract, `penalties.empty` keeps its heading and
  `not_computable` is 0. With every contract not computable, there are no bars and `not_computable == n`.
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
- **`proc_or.contract`:** one added constant. `solver_status` is unchanged for every other consumer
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
