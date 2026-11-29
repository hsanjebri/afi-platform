# Rassed: completion forecast and ask the data

- **Issue:** #78 (labels `features`, `rassed`, `wave-3`; milestone Phase 2)
- **Status:** Draft, awaiting the Codex audit
- **Kind / product:** features · rassed
- **Base:** `origin/main` at `79e5906` (includes #77's PR #240, merge `b3f2c7e`)
- **Branch / worktree:** `issue-78-completion-forecast-ask-data`,
  `/mnt/c/Users/yager/Desktop/projects/hackathons/AFI-wt/issue-78-completion-forecast-ask-data`
- **Modules touched:** `platform/modules/proc_or`, `platform/modules/insights`, `platform/app` (routes, access),
  `web/`
- **Plan item:** R2-08 · phase 2 · wave 3
- **Date:** 2026-11-29

## Context

The Rassed dashboard (#74, #77) shows where every tender stands today, but not when each zone's open
tenders will be finished, and the Director General has to read charts to answer a simple question such as
"how many tenders are late in Sfax?". R2-08 asks for two things: per zone, a range of likely finish dates
derived from the critical path, and a box where a person types a question in French or Arabic and gets a
number computed by code.

The scope ruling posted on the issue binds this plan: the forecast is P10/P50/P90 from `proc_or`'s Monte
Carlo, seeded in tests, labelled "simulé" when a step has fewer than 5 historical cases, and lots with
missing or out-of-order dates are counted as not forecast. "Ask the data" answers only from a fixed list of
code-owned metrics with filters (governorate, zone, procedure, step, period), shows the definition and the
as-of date, parses deterministically, answers out-of-list questions with the list of metrics, and follows
the dashboard's permissions (risk-derived metrics only for risk readers). Done when "combien d'appels
d'offres en retard à Sfax ?" and its Arabic equivalent return the count a direct computation gives.

The repository is public: every fixture below is synthetic and described by shape only.

## Current state

Evidence from the worktree at `79e5906`.

**proc_or (Monte Carlo and critical path)**

- `platform/modules/proc_or/simulate.py:51-57` `lot_state(lot, as_of)`: `k` is the last step that has a
  date; returns `None` only when the lot has no step date at all. It does not check the order of dates.
- `platform/modules/proc_or/simulate.py:60-62` `lot_uniforms(lot, seed, n_runs)`: per-lot RNG
  `default_rng([seed, lot.n*100 + (lot.lot_index or 0)])`, so draws do not depend on which other lots run.
- `platform/modules/proc_or/simulate.py:70` `simulate_lot(lot, as_of, s, samples, cal, u) -> SimResult | None`;
  `SimResult.days[step]` (`simulate.py:40-44`) is the array of projected day offsets from `as_of` per remaining
  step, empirical bootstrap, `signature_date` drawn uniform on `ORSettings.signature_delay_days` because AFI
  has no signature dates (`service.py:98`, assumption text).
- `platform/modules/proc_or/risk.py:17` `critical_path(...)` is a median projection plus a CPM pass; the AFI
  chain makes every step critical. `risk.py:80` `lot_risk(...)` computes per-lot
  `signature_p10/p50/p90` with `np.quantile(..., method="lower")` but needs `j120`.
- `platform/modules/proc_or/durations.py:13` `THIN_SAMPLES = 5`; `durations.py:16-36`
  `observed_durations(lots, as_of)` keys samples by destination step, one sample per `(n, a.date, b.date)`,
  negatives excluded as `DataAnomaly`; `durations.py:39-40` `thin_steps(samples)`.
- `platform/modules/proc_or/service.py:71-91` `build_context(s, lots=None, plan=None, as_of=None)` gives
  `samples` and calendars; passing `plan=[]` avoids reading the plan.
- `platform/modules/proc_or/contract.py:20` `OPEN_STATUSES`; `contract.py:142-151` `StepDurationSamples`,
  `ObservedStepDurations`; `contract.py:424-427` `observed_step_durations`. No contract function returns
  sampled finish dates or anything grouped.
- `platform/kernel/results.py:9` `SIMULATED = "simulé"`.

**proc_contracts (lots)**

- `platform/modules/proc_contracts/contract.py:36-85` `TenderLot`: step dates, `j120`, `j120_minus_45`,
  `status`, `nature`, `zone`, `governorate`, `location_status`. No `procedure` field: the dashboard's
  "procedure" filter matches `lot.nature` (`platform/modules/insights/dashboard_context.py:87-110`, `_field_matches` inside `select_lots`).
- `contract.py:20-23` `TenderStatus`; `contract.py:26-29` `STEPS` (seven dates).
- `zone` and `governorate` are free text, proposed from the Arabic tender object by
  `proc_contracts/locations.py` or set by a person (`location_status`).

**insights (dashboard)**

- `platform/modules/insights/contract.py:42` `RISK_READERS` = procurement_officer, committee_secretariat,
  director_general, equal to `PLANNING` (`platform/app/access.py:20`).
- `contract.py:45-57` `DashboardFilters(start, end, zone, procedure, directorate)`, `AppliedFilters`. No
  governorate and no step filter.
- `dashboard_context.py:78-80` `is_expired`: "Expired only after J120; on the J120 day the offer is still
  valid." `select_lots`, `validate_filters`, `launch_month` (period on TUNEPS insertion, else opening,
  else plan month), `TIMELINE_STATUSES` (`dashboard_context.py:17`, published..approved_waiting_signature); `select_lots` at `:95`, `validate_filters` at `:51`, `launch_month` at `:66`.
- `dashboard_timeline.py` `build_summary`: `Summary.j120_expired` is shown to every dashboard reader;
  `dashboard_phase2.py:168` `zones_from` counts `expired` per zone for every reader.
- `contract.py:488-499` `rassed_dashboard` and `rassed_phase_two` delegate lazily to their service modules.
- `platform/modules/insights/adapters/http.py:1-34` holds **only** `GET /dashboard/rassed`. The
  `/dashboard/rassed/phase-two` and `/dashboard/dalila` handlers were deleted by commit `1cd73a0` (a merge
  fix-up of #165) while their POLICY rows remain (`app/access.py:121-122`), so
  `app/tests/test_access.py::test_policy_covers_every_route_exactly` and the phase-two/Dalila API tests are
  expected to fail on this base. Not caused by this issue; U0 restores them.

**app / access**

- `platform/app/access.py:120-122` dashboard POLICY rows, `READ_TENDERS` (`access.py:17`).
- `platform/app/tests/test_access.py:229-322` `LITERAL_MATRIX`; `:297-299` dashboard rows;
  `:329-334` `test_literal_matrix_equals_policy` (`len(LITERAL_MATRIX) == len(POLICY)` plus set and per-key
  equality); `:72-77` `test_policy_covers_every_route_exactly`.

**Prior art reused**

- `platform/modules/language/contract.py:112` `normalize_arabic(text)` (contract-safe import).
- `platform/modules/dalila_tools/config/governorates.yaml`: the 24 governorates with French and Arabic names
  (public geography, `status: to_confirm`). Cannot be imported from insights (dalila module); its 24 names
  are copied into insights.
- `platform/modules/proc_legal_assistant/notes.py` closed-choice pattern (model picks among fixed ids,
  local `ollama.chat`, `fallbacks: []`). Not used here; see Approach.
- Web: `web/components/rassed/phase-two-section.tsx` (separately fetched async section in `Suspense`),
  `web/app/[locale]/(rassed)/rassed/legal/actions.ts` + `ask-form.tsx` (server action plus `useActionState`
  client form), `web/lib/api.ts` (`apiGet`, `apiPost`, `ApiUnavailable`), `web/tests/i18n.test.ts` (same
  keys in fr/ar, every Arabic value contains Arabic script), `web/tests/rassed-page.test.ts` (asserts exactly
  one `<Suspense` on the page and no `"use client"` under `web/components/rassed/`).

**What does not exist**

- No per-zone or grouped forecast; no function exposing sampled finish dates; nothing links a lot's thin
  remaining steps to a label; no "not forecast" reason for out-of-order dates (`lot_state` simulates them).
- No definition of "late" (`en retard`) for a tender. Nearest: `is_expired` (past J120), alert level
  `overdue` (label "retard", per milestone), plan slip `months_late`, the inactive 15-day evaluation target.
- No governorate filter or step filter in insights; no near-J120 count; no average evaluation days helper
  (`TenderLot.evaluation_days` is an import-day snapshot).
- No metric catalogue, question parser, question route, or registered inference task for it.
- No Python governorate list outside `dalila_tools`; no list of AFI zones anywhere (zones are free text in
  the lot data, mostly Arabic); no French zone names.

## Approach

**1. Forecast (proc_or, then insights).** A new `proc_or` contract function,
`completion_forecast(groups, lots, as_of, settings)`, takes a mapping `group key -> lot ids` and the
portfolio. For each lot it decides "forecast" or a skip reason, simulates the forecast lots with the
existing `simulate_lot` and `lot_uniforms`, and for each group takes, run by run, the **latest**
`signature_date` among its forecast lots: the group's completion is the day its last open lot is signed.
P10/P50/P90 of that per-run maximum, `method="lower"`, become dates. `insights.rassed_forecast` groups the
dashboard's selected lots by `(governorate, zone)` exactly like `zones_from` and calls it once.

Rules (each has a test in U1):

- **R1 Skip reasons, one per lot, in this precedence:** `not_open` (status not in `OPEN_STATUSES`) >
  `expired` (`as_of > j120.date()`, same rule as `is_expired`) > `missing_dates` (no `opening`, or a step of
  `STEPS` between `opening` and the last dated step has no date, or `simulate_lot` returns `None`) >
  `out_of_order` (two present dates, consecutive in `STEPS` order, where the later step is strictly earlier;
  equal dates are allowed). Skipped lots are counted, never simulated, never guessed.
- **R2 Thin means simulé:** a forecast lot's remaining steps are `STEPS[k+1:]` (`k` from `lot_state`). If any
  remaining step of any forecast lot in the group has fewer than `THIN_SAMPLES` (5) observed samples, the
  group is `simulated=True`, `label="simulé"`, and `thin_steps` lists those steps in `STEPS` order. Exactly 5
  samples is not thin. Otherwise `simulated=False`, `label=None`. Consequence, stated not hidden: AFI's
  files have no signature dates, so `signature_date` has 0 samples and every range on real data is
  "simulé" until signature dates exist.
- **R3 Determinism:** same lots, `as_of` and settings give identical output, whatever the order of groups or
  of ids within a group (per-lot RNG).
- **R4 Empty group:** a group with no forecast lot has `p10 = p50 = p90 = None`; never a date.
- **R5 Bounds:** unknown lot id, or an id repeated inside one group, raises `ValueError`; more than
  `MAX_FORECAST_LOTS = 1000` distinct ids raises `ValueError`.

Rejected: pooling every lot's draws into one distribution (answers "when does a typical lot finish", not
"when is the zone done"); averaging the per-lot `signature_p50` (not a quantile of anything).

**2. Ask the data (insights).** Deterministic only: **no model is used.** The keyword parser covers the
ruling's done-when in both languages, and the closed-choice model would add a local runtime dependency and
a failure mode for no gain at this scope. If a later issue wants it, `proc_legal_assistant/notes.py` is the
pattern (choice among `MetricId` values only, local task, reply text never read).

The fixed catalogue (`insights/ask_metrics.py`), with French and Arabic name, definition and unit written in
code:

| id | value | filters | risk |
| --- | --- | --- | --- |
| `late_tenders` | distinct tenders (`n`) having at least one lot with status in `TIMELINE_STATUSES`, `opening` and `j120` set, and `as_of > j120` (offers expired before signature); `lots` = those lots | governorate, zone, procedure, step, period | no |
| `open_tenders` | distinct tenders having at least one lot with status in `TIMELINE_STATUSES` (launched, neither signed nor unsuccessful); `lots` = those lots | governorate, zone, procedure, step, period | no |
| `near_j120_lots` | lots with status in `TIMELINE_STATUSES`, not expired, `j120_minus_45` set and `as_of >= j120_minus_45` (offer validity ends within 45 days) | governorate, zone, procedure, step, period | **yes** |
| `avg_evaluation_days` | mean of `(evaluation_report - sent_for_evaluation).days` over lots with both dates, report not after `as_of`, duration >= 0; rounded half-up to 0.1; `lots` = cases | governorate, zone, procedure, period | no |
| `completion_forecast` | `completion_forecast` over the filtered open lots as one group | governorate, zone, procedure | **yes** |

Why `late_tenders` is not risk-gated: it is an observed fact (kernel `OBSERVED`, "offers already expired")
that the dashboard already shows to every reader (`Summary.j120_expired`, `ZoneProgress.expired`). The
ruling's "J120" risk metric is the forward-looking one, `near_j120_lots`, which is gated. Flagged in the
open questions in case the decision-maker reads it differently; the gate is one set membership to flip.

Filters: governorate is matched by code (both the question and each lot's `governorate` text resolve through
`insights/geo.py`); zone and procedure are matched against the distinct `zone` and `nature` values of the
portfolio; step is a stage among `TIMELINE_STATUSES`; period is `start`/`end` `YYYY-MM` on `launch_month`,
through the existing `select_lots`. `DashboardFilters` is not changed.

Rules (each has a test):

- **R6 Numbers from code:** every number in an `AskAnswer` is computed by `ask_metrics`; the `insights.ask*`
  modules import neither `modules.inference` nor `modules.agent` (AST test).
- **R7 Never a guess:** no metric recognised gives `out_of_scope` with the reader's available metrics and
  `value=None`. A place-like term that is not a known governorate, zone or procedure gives `unknown_place`
  with the term and the 24 governorates, `value=None`. Two governorates, two zones or two steps give
  `ambiguous`. A filter the metric does not accept gives `unsupported_filter`. None of these returns a
  number.
- **R8 Permissions:** a reader outside `RISK_READERS` never receives `near_j120_lots` or
  `completion_forecast` in `available_metrics`, and asking for one gives `restricted` with `value=None`
  and `forecast=None`; no simulation runs.
- **R9 Every answer carries** `metric` (with its definitions), `filters` as applied, `as_of`, and `label`
  (`OBSERVED` for counts and means, the forecast's label for the forecast).
- **R10 Zero is an answer:** a known governorate with no matching lot answers `0` (status `answered`), not
  `no_data`. `no_data` is only for a mean with no case or a forecast with no forecast lot.
- **R11 The question is never logged or stored:** no log record contains the question text (caplog test).

Metric precedence when several keyword sets match: `near_j120_lots` > `late_tenders` >
`completion_forecast` > `avg_evaluation_days` > `open_tenders` ("en cours ... en retard" is late).

Place resolution: when one span matches both a governorate and a zone, the governorate wins unless the
question contains a zone keyword (`zone`, `منطقة`). Unknown-place detection fires on the token after a
French preposition (`à`, `au`, `aux`, `dans`, `gouvernorat de|d'`, `région de|d'`, `wilaya de|d'`, one
article `la|le|les|l'` skipped) or after the Arabic words `في`, `ولاية`, `بولاية`, `منطقة`, `بمنطقة`, when
that token is not a known place term, not a vocabulary keyword (metric, step, period words) and not in a
short allow-list (`ce, cette, date, jour, présent, total, cours, attente, commission, fin, partir`;
`مرحلة, طور, انتظار, اللجنة, التقييم, هذا, هذه, شهر, سنة`).

**3. Routes.** `GET /dashboard/rassed/forecast` (same query parameters as `/dashboard/rassed`) returns
`ZoneForecasts`; a non-risk reader gets `risk_access="restricted"`, `zones=[]`, and no simulation runs.
`POST /dashboard/rassed/ask` with `{"question": str}` (1 to 500 characters) returns `AskAnswer`. Both
`READ_TENDERS`; risk gating in the payload, like the dashboard. POLICY and `LITERAL_MATRIX` grow by 2.

**4. Screens.** A forecast table streamed in its own `Suspense` section below the phase 2 section, and an
"ask the data" box (server action plus client form in the route folder, since
`web/components/rassed/` must stay free of `"use client"`). Both fr and ar, RTL via the existing layout.

## Contract shapes (binding for every unit)

`platform/modules/proc_or/contract.py`, added after `ObservedStepDurations` (after line 151) and after
`observed_step_durations` (after line 427):

```python
ForecastSkip = Literal["not_open", "expired", "missing_dates", "out_of_order"]
MAX_FORECAST_LOTS = 1000

class GroupForecast(BaseModel):
    key: str
    lots: int                                   # ids received for the group
    forecast_lots: int
    not_forecast: dict[ForecastSkip, int]       # zero counts omitted
    p10: date | None
    p50: date | None
    p90: date | None                            # all None when forecast_lots == 0
    thin_steps: list[str]                       # STEPS order
    simulated: bool                             # == bool(thin_steps)
    label: str | None                           # SIMULATED when simulated, else None
    flags: list[str]                            # sorted union of SimResult.flags

class CompletionForecast(BaseModel):
    as_of: date
    n_runs: int
    seed: int
    thin_threshold: int
    observed_samples: dict[str, int]            # step -> sample count
    groups: list[GroupForecast]                 # input order

def completion_forecast(groups: dict[str, list[str]], lots: list[TenderLot], as_of: date | None = None,
                        settings: ORSettings | None = None) -> CompletionForecast:
    from modules.proc_or import forecast
    return forecast.completion_forecast(groups, lots, as_of, settings)
```

`platform/modules/insights/contract.py`, models added after `PhaseTwoCharts` (after line 368), functions
after `rassed_phase_two` (after line 499):

```python
MetricId = Literal["late_tenders", "open_tenders", "near_j120_lots", "avg_evaluation_days",
                   "completion_forecast"]
FilterName = Literal["governorate", "zone", "procedure", "step", "period"]
StageStep = Literal["published", "opened", "under_evaluation", "evaluated", "at_commission",
                    "approved_waiting_signature"]
AskStatus = Literal["answered", "no_data", "out_of_scope", "unknown_place", "ambiguous",
                    "unsupported_filter", "restricted"]
ASK_MAX = 500

class GovernorateRef(BaseModel):
    code: int
    fr: str
    ar: str

class MetricInfo(BaseModel):
    id: MetricId
    name_fr: str; name_ar: str
    definition_fr: str; definition_ar: str
    unit_fr: str; unit_ar: str
    filters: list[FilterName]
    risk: bool

class AskFilters(BaseModel):
    governorate: GovernorateRef | None = None
    zone: str | None = None
    procedure: str | None = None
    step: StageStep | None = None
    start: str | None = None                    # YYYY-MM
    end: str | None = None

class ForecastRange(BaseModel):
    lots: int
    forecast_lots: int
    not_forecast: dict[str, int]
    p10: date | None; p50: date | None; p90: date | None
    simulated: bool
    label: str | None
    thin_steps: list[str]

class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=ASK_MAX)

class AskAnswer(BaseModel):
    status: AskStatus
    as_of: date
    metric: MetricInfo | None = None
    filters: AskFilters = AskFilters()
    value: int | float | None = None
    lots: int | None = None
    forecast: ForecastRange | None = None
    label: str | None = None
    unknown_term: str | None = None
    candidates: list[str] = []
    available_metrics: list[MetricInfo]         # always, filtered to the reader
    governorates: list[GovernorateRef] = []     # filled on unknown_place

class ZoneForecast(BaseModel):
    governorate: str | None                     # the lot text, like ZoneProgress
    zone: str                                   # a value or UNSET
    lots: int                                   # selected lots in the zone, any status
    open_lots: int                              # status in TIMELINE_STATUSES
    forecast: ForecastRange

class ZoneForecasts(BaseModel):
    as_of: date
    risk_access: RiskAccess
    zones: list[ZoneForecast]                   # [] when restricted
    applied: AppliedFilters
    n_runs: int | None
    seed: int | None
    thin_threshold: int | None                  # None when restricted

def rassed_forecast(filters: DashboardFilters, include_risk: bool, as_of: date | None = None) -> ZoneForecasts:
    from modules.insights import dashboard_forecast
    return dashboard_forecast.rassed_forecast(filters, include_risk, as_of)

def ask_data(question: str, include_risk: bool, as_of: date | None = None) -> AskAnswer:
    from modules.insights import ask
    return ask.answer(question, include_risk, as_of)
```

The web mirrors these JSON shapes in `web/lib/rassed-forecast.ts` and `web/lib/rassed-ask.ts`.

## Work units

All Python paths are relative to `platform/`, web paths to `web/`. No unit installs anything or starts a
service. No issue numbers in code or comments.

### U0: restore the two dashboard handlers missing on main

- **Module:** `platform/modules/insights`
- **Depends on:** none
- **Files:** `modules/insights/adapters/http.py` (lines 1-34, whole file).
- **Change:** first check `git log origin/main -- platform/modules/insights/adapters/http.py`: if main has
  restored the handlers since `79e5906`, rebase and drop this unit. Otherwise restore `get_dalila_dashboard`
  (`GET /dashboard/dalila`) and `get_rassed_phase_two` (`GET /dashboard/rassed/phase-two`) exactly as they
  were before commit `1cd73a0` (`git show 1cd73a0^:platform/modules/insights/adapters/http.py`), fixing the
  broken merge there: one module docstring ("the Rassed dashboard, its phase 2 charts and the Dalila
  dashboard"), one import line for the insights models (`RISK_READERS, DalilaDashboard, DashboardFilters,
  InsightsUnavailable, PhaseTwoCharts, RassedDashboard`), `from datetime import date`, the
  `dalila_tools.contract` import of `DataChanged, DataNotImported`, and two blank lines between handlers.
- **Tests:** existing `app/tests/test_api_rassed_phase2.py`, the Dalila dashboard API test, and
  `app/tests/test_access.py::test_policy_covers_every_route_exactly` go from red to green.
- **Done when:** `pytest app/tests/test_access.py app/tests/test_api_rassed_phase2.py -q` is green.

### U1: proc_or completion forecast

- **Module:** `platform/modules/proc_or`
- **Depends on:** none
- **Files:** `modules/proc_or/contract.py` (insert after line 151 and after line 427),
  `modules/proc_or/forecast.py` (new), `modules/proc_or/tests/test_forecast.py` (new).
- **Change:** the contract shapes above. `forecast.completion_forecast`: `s = settings or ORSettings()`;
  validate ids (R5); `ctx = service.build_context(s, lots=lots, plan=[], as_of=as_of)`; for each distinct
  id, classify per R1 (implement the gap and order checks in `forecast.py`, do not change `lot_state`);
  simulate each forecast lot once with `lot_uniforms(lot, s.seed, s.n_runs)` and
  `simulate_lot(lot, ctx.as_of, ctx.settings, ctx.samples, ctx.cal, u)`, keeping `days["signature_date"]`
  (cache per lot, a lot may sit in several groups); per group, `np.max` across its forecast lots' arrays,
  `np.quantile(arr, [0.1, 0.5, 0.9], method="lower")`, date = `as_of + timedelta(days=int(q))`; thin per R2
  from `ctx.samples` and `THIN_SAMPLES`; `observed_samples = {step: len(arr)}`.
- **Tests** (`test_forecast.py`, builders from `modules/proc_or/tests/helpers.py`, small `n_runs` such as
  `ORSettings(n_runs=500, seed=42, use_session_calendars=False)`):
  - `test_five_cases_per_step_is_not_simulated`: history of 5 signed lots of distinct tenders with all seven
    dates and positive gaps, one open lot at `evaluation_report`: `simulated is False`, `label is None`,
    `thin_steps == []`.
  - `test_four_cases_on_one_step_is_simulated`: same but one history lot lacks `board_date`, so
    `board_date` has 4 samples: `simulated is True`, `label == "simulé"`, `"board_date" in thin_steps`.
  - `test_thin_step_already_passed_does_not_label`: thin `sent_for_evaluation` but the open lot is past it:
    not simulated.
  - `test_missing_opening_is_not_forecast`, `test_gap_between_dated_steps_is_not_forecast`
    (`sent_for_evaluation` missing, `evaluation_report` set), `test_out_of_order_dates_are_not_forecast`
    (`evaluation_report` one day before `sent_for_evaluation`), `test_equal_consecutive_dates_are_forecast`.
  - `test_expired_and_not_open_are_counted_apart`: a lot one day past J120 is `expired`, a lot exactly on
    J120 is forecast, a signed lot is `not_open`; precedence holds for a signed lot with no opening
    (`not_open`).
  - `test_group_is_the_latest_lot`: two open lots; group P50 >= each lot's own single-lot group P50.
  - `test_empty_group_has_no_dates`: a group whose only lot is skipped has `forecast_lots == 0` and all
    quantiles `None`; a group with an empty id list likewise.
  - `test_same_seed_same_result_any_order`: groups and ids shuffled, identical output.
  - `test_unknown_or_repeated_id_raises`, `test_too_many_lots_raises` (1001 ids).
- **Done when:** `pytest modules/proc_or -q` is green and `lint-imports` passes.

### U2: insights contract for the forecast and the question

- **Module:** `platform/modules/insights`
- **Depends on:** none
- **Files:** `modules/insights/contract.py` (models after line 368, functions after line 499),
  `modules/insights/tests/test_ask_contract.py` (new).
- **Change:** exactly the insights shapes above. Functions delegate lazily to `dashboard_forecast` (U4) and
  `ask` (U5), which do not exist yet; the lazy import keeps `contract.py` importable.
- **Tests:** `test_ask_request_bounds` (empty and 501 characters rejected, 500 accepted);
  `test_answer_defaults_carry_no_number` (`AskAnswer(status="out_of_scope", as_of=..., available_metrics=[])`
  has `value is None`, `forecast is None`); `test_metric_ids_closed` (the `MetricId` literal has exactly the
  five ids).
- **Done when:** `pytest modules/insights/tests/test_ask_contract.py modules/insights/tests/test_contract.py -q`
  is green.

### U3a: governorates in French and Arabic

- **Module:** `platform/modules/insights`
- **Depends on:** U2 (`GovernorateRef`)
- **Files:** `modules/insights/geo.py` (new), `modules/insights/tests/test_geo.py` (new).
- **Change:** `GOVERNORATES: tuple[GovernorateRef, ...]`, the 24 entries copied from
  `modules/dalila_tools/config/governorates.yaml` (code, fr, ar), with a comment that the list is public
  geography and the dalila file stays the evidence. `ALIASES: dict[int, tuple[str, ...]]` for spelling
  variants (French without accents or article: `Beja`, `Kef`, `Le Kef`, `Gabes`, `Medenine`, `Kebili`,
  `Manouba`, `La Manouba`; Arabic with and without `ال`). `fold(text)`: casefold, NFD accent strip,
  `normalize_arabic` from `modules.language.contract`, apostrophes unified, whitespace collapsed.
  `governorate_terms() -> list[tuple[str, int]]` (folded term, code), longest first.
  `resolve_governorate(value: str | None) -> int | None` for lot text: folds, drops a leading `ولاية` or
  `gouvernorat de`, exact match on a term. `by_code(code) -> GovernorateRef`.
  `ZONE_ALIASES: tuple[tuple[str, str], ...] = ()` (French zone name, Arabic zone value), empty and marked
  to_confirm: no French zone names exist in the repository.
- **Tests:** `test_twenty_four_unique_codes`; `test_resolves_arabic_french_and_variants` (`صفاقس`,
  `ولاية صفاقس`, `Sfax`, `SFAX`, `sfax ` all give the Sfax code; `Le Kef` and `الكاف` agree);
  `test_unknown_value_resolves_to_none` (`Paris`, empty, `None`).
- **Done when:** `pytest modules/insights/tests/test_geo.py -q` is green.

### U3b: deterministic question parser

- **Module:** `platform/modules/insights`
- **Depends on:** U2 (`MetricId`, `StageStep`)
- **Files:** `modules/insights/ask_vocab.py` (new), `modules/insights/ask_parse.py` (new),
  `modules/insights/tests/test_ask_parse.py` (new).
- **Change:** `ask_vocab.py` holds code-owned keyword tuples, already folded the way `parse` folds:
  per metric (late: `retard`, `en retard`, `expire`, `متاخر`, `متاخره`, `تاخير`, `تاخر`; open: `ouvert`,
  `en cours`, `مفتوح`, `جاري`; near J120: `j120`, `j-120`, `bientot expir`, `expirent bientot`,
  `قريب من الانتهاء`, `اجل 120`; mean evaluation: `duree moyenne`, `delai moyen`, `moyenne`, `معدل`,
  `متوسط` combined with `evaluation` / `تقييم`; forecast: `prevision`, `quand`, `date de fin`,
  `achevement`, `توقع`, `متى`, `انتهاء`), per stage step (`en evaluation`, `en cours d'evaluation`,
  `قيد التقييم`, `في مرحلة التقييم` -> under_evaluation; `en commission`, `لدى اللجنة` -> at_commission;
  `en attente de signature`, `في انتظار الامضاء`, `في انتظار التوقيع` -> approved_waiting_signature; and so
  on), period words (`cette annee`, `هذه السنة`, `ce mois`, `هذا الشهر`, a four-digit year, French month
  names and the Tunisian Arabic month names `جانفي` to `ديسمبر`), the zone keywords, the two allow-lists and
  the preposition lists from the Approach. `ask_parse.py`:

  ```python
  @dataclass(frozen=True)
  class Vocabulary:
      governorates: tuple[tuple[str, int], ...]   # (folded term, code), longest first
      zones: tuple[tuple[str, str], ...]          # (folded term, zone value)
      procedures: tuple[tuple[str, str], ...]     # (folded term, nature value)

  @dataclass(frozen=True)
  class Parsed:
      metrics: tuple[MetricId, ...]               # every metric whose keywords matched, precedence order
      governorates: frozenset[int]
      zones: frozenset[str]
      procedures: frozenset[str]
      steps: frozenset[StageStep]
      start: str | None
      end: str | None
      unknown_terms: tuple[str, ...]              # original spelling

  def parse(question: str, vocab: Vocabulary, as_of: date) -> Parsed: ...
  ```

  Matching is on whole words of the folded question, with the Arabic proclitics `ب`, `و`, `ل`, `في` allowed
  before a place term (`بصفاقس`). A month without a year takes `as_of`'s year; `cette année` is
  `YYYY-01..YYYY-12`; `ce mois` is `as_of`'s month. The governorate-versus-zone rule and unknown-place rule
  are as in the Approach. `parse` is pure: no I/O, no settings.
- **Tests** (vocabulary built inline; the zone value is a synthetic Arabic phrase, not AFI data):
  - `test_done_when_french` and `test_done_when_arabic`: "combien d'appels d'offres en retard à Sfax ?" and
    "كم عدد طلبات العروض المتأخرة في صفاقس ؟" give `metrics[0] == "late_tenders"`, the Sfax code, no unknown.
  - `test_arabic_proclitic_place` ("بصفاقس").
  - `test_unknown_governorate_french` ("... en retard à Paris ?" -> `unknown_terms == ("Paris",)`) and
    `test_unknown_governorate_arabic` ("... في باريس").
  - `test_allow_listed_words_are_not_places` ("à ce jour", "à la commission", "في مرحلة التقييم").
  - `test_precedence_late_over_open`, `test_no_metric_word_gives_empty_metrics`.
  - `test_period_month_and_year` (French and Arabic month names; "en 2026").
  - `test_two_governorates_are_both_returned` (ambiguity is decided by U5).
  - `test_zone_wins_only_with_zone_keyword`.
- **Done when:** `pytest modules/insights/tests/test_ask_parse.py -q` is green.

### U4: zone forecast view

- **Module:** `platform/modules/insights`
- **Depends on:** U1 (`completion_forecast`), U2 (models)
- **Files:** `modules/insights/dashboard_forecast.py` (new), `modules/insights/tests/test_dashboard_forecast.py`
  (new).
- **Change:** `rassed_forecast(filters, include_risk, as_of=None, settings=None)`: `validate_filters`;
  `day = as_of or get_settings().today()`; `all_lots = contracts.list_tenders()`;
  `selected, undated = select_lots(all_lots, filters)`; group by `(lot.governorate, lot.zone or UNSET)`
  (lots with neither: governorate `None`, zone `UNSET`); if not `include_risk`, return
  `risk_access="restricted"`, `zones=[]`, `n_runs=None`, `seed=None` **without calling proc_or**. Otherwise
  one call `proc_or.completion_forecast({key: [ids of the zone's lots in TIMELINE_STATUSES]}, all_lots, day,
  settings)` and map each `GroupForecast` to `ForecastRange`. Key format: `f"{governorate or ''}\x1f{zone}"`.
  Zones sorted by governorate then zone (Python string order). `ORSettings` default unless a module-level
  `OR_SETTINGS` is set (tests lower `n_runs`, as `dashboard_phase2` does). `thin_threshold` from the result, `None`
  when restricted.
- **Tests** (`modules/insights/tests/dashboard_helpers.py` `lot(...)`, `InMemoryRepository`):
  `test_restricted_reader_gets_no_zone_and_no_simulation` (monkeypatch `completion_forecast` to raise);
  `test_zone_with_only_signed_lots_has_no_dates` (empty zone: `open_lots == 0`, quantiles `None`);
  `test_zone_filter_matching_nothing_gives_no_zone`; `test_four_vs_five_history_cases_propagates_label`;
  `test_not_forecast_counts_reach_the_zone` (one out-of-order lot in the zone);
  `test_fixed_seed_gives_fixed_dates` (two calls, equal).
- **Done when:** `pytest modules/insights/tests/test_dashboard_forecast.py -q` is green.

### U5: metric catalogue and the answer

- **Module:** `platform/modules/insights`
- **Depends on:** U2, U3a, U3b, U4
- **Files:** `modules/insights/ask_metrics.py` (new), `modules/insights/ask.py` (new),
  `modules/insights/tests/test_ask_metrics.py` (new), `modules/insights/tests/test_ask.py` (new).
- **Change:** `ask_metrics.py`: `CATALOGUE: tuple[MetricInfo, ...]` (the table in the Approach, French and
  Arabic texts written here, units "appels d'offres" / "طلبات عروض", "lots" / "أقساط", "jours" / "أيام",
  "dates" / "تواريخ"); `available(include_risk) -> list[MetricInfo]`; `select(lots, filters: AskFilters)`
  applying zone, procedure and period through `select_lots(DashboardFilters(start, end, zone, procedure))`,
  then governorate by `geo.resolve_governorate(lot.governorate) == code`, then step by `lot.status == step`;
  one pure function per metric taking `(lots, as_of)` and returning `(value, lots_counted)`;
  `forecast_metric(selected, all_lots, as_of, settings)` calling `proc_or.completion_forecast` with one group.
  `ask.py` `answer(question, include_risk, as_of=None, settings=None)`: `day`; `all_lots = list_tenders()`;
  build `Vocabulary` from `geo.governorate_terms()`, the distinct non-empty `zone` values (folded, plus the
  value with a leading `المنطقة الصناعية` / `zone industrielle` removed when 3 or more characters remain,
  plus `ZONE_ALIASES`) and the distinct `nature` values; `parse`; then in this order: unknown terms ->
  `unknown_place`; more than one governorate, zone, procedure or step -> `ambiguous` with `candidates`;
  no metric -> `out_of_scope`; risk metric and not `include_risk` -> `restricted`; a parsed filter the
  metric does not accept -> `unsupported_filter`; else compute. `label` per R9. Never log the question.
- **Tests:**
  - `test_ask_metrics.py`: `test_late_counts_tenders_not_lots` (one tender with two expired lots counts 1,
    `lots == 2`); `test_late_boundary_on_j120_day` (on the J120 day not late, the day after late);
    `test_late_excludes_signed_unsuccessful_not_launched`; `test_near_j120_boundary` (on `j120_minus_45`
    counted, the day before not, expired not); `test_avg_evaluation_rounding_and_exclusions` (negative and
    future reports excluded, one decimal half-up); `test_avg_evaluation_no_case_is_none`;
    `test_governorate_filter_by_code` (lot texts `صفاقس`, `ولاية صفاقس`, `Sfax` all counted, a lot with an
    unresolvable governorate never counted); `test_step_filter`; `test_period_filter`.
  - `test_ask.py`: `test_done_when_french_equals_direct_count` and `test_done_when_arabic_equals_direct_count`
    (synthetic portfolio through `InMemoryRepository`; expected value computed in the test by a direct
    comprehension over the fixture: status in the six open statuses, `opening` and `j120` set,
    `as_of > j120`, governorate resolving to Sfax, distinct `n`; assert `status == "answered"`, value equal,
    `metric.id == "late_tenders"`, `metric.definition_fr` equal to the catalogue text, `as_of`);
    `test_known_governorate_without_lots_answers_zero`; `test_unknown_governorate_gives_list_not_number`
    (French and Arabic); `test_out_of_scope_lists_metrics_for_reader` (non-risk list has 3 ids, risk list 5);
    `test_risk_metric_restricted_for_non_risk_reader` (monkeypatch `completion_forecast` to raise; asks
    "lots proches de J120 à Sfax" and "prévision pour Sfax"); `test_unsupported_filter`
    (mean evaluation with a step); `test_two_governorates_ambiguous`; `test_forecast_answer_has_range_and_label`;
    `test_question_never_logged` (caplog at DEBUG, the question text absent);
    `test_ask_modules_import_no_model` (AST over `ask.py`, `ask_parse.py`, `ask_vocab.py`, `ask_metrics.py`,
    `geo.py`: no import of `modules.inference` or `modules.agent`).
- **Done when:** `pytest modules/insights -q` is green and `lint-imports` passes.

### U6: routes and access

- **Module:** `platform/modules/insights` adapter and `platform/app`
- **Depends on:** U0, U5 (and U4 through U5)
- **Files:** `modules/insights/adapters/http.py` (append after the handlers U0 leaves), `app/access.py`
  (two rows after line 122), `app/tests/test_access.py` (two rows after line 299 in `LITERAL_MATRIX`),
  `app/tests/test_api_rassed_forecast.py` (new), `app/tests/test_api_rassed_ask.py` (new).
- **Change:** `GET /dashboard/rassed/forecast`, `response_model=ZoneForecasts`, same five query parameters
  and 401/422 handling as `get_rassed_dashboard`, `include_risk=has_any_role(user, RISK_READERS)`.
  `POST /dashboard/rassed/ask`, body `AskRequest`, `response_model=AskAnswer`, calls
  `contract.ask_data(body.question, include_risk=...)`; `ValueError` -> 422. POLICY rows
  `("GET", "/dashboard/rassed/forecast"): READ_TENDERS` and `("POST", "/dashboard/rassed/ask"): READ_TENDERS`;
  `LITERAL_MATRIX` rows with `_READ`. `len(LITERAL_MATRIX) == len(POLICY)` holds with both 2 larger than on
  the base (U0 adds handlers, not rows).
- **Tests:** `test_api_rassed_ask.py`, pattern of `app/tests/test_api_rassed_dashboard.py` (`_client`, `_use`):
  `test_done_when_french_route` and `test_done_when_arabic_route` (risk reader and a non-risk reader such as
  `evaluation_member` both get the direct count; the response carries `metric.definition_fr`,
  `metric.definition_ar` and `as_of`); `test_risk_metric_restricted_over_http` (non-risk reader, status
  `restricted`, no `value`, no forecast); `test_question_too_long_is_422`; `test_role_outside_read_tenders_is_403`
  (`legal_admin`). `test_api_rassed_forecast.py`: `test_risk_reader_gets_zones`,
  `test_non_risk_reader_gets_restricted_and_no_dates` (no `p10`/`p50`/`p90` key with a value),
  `test_bad_period_is_422`.
- **Done when:** `pytest app -q` is green and `lint-imports` passes.

### W1: web data types, validators and messages

- **Module:** `web/`
- **Depends on:** none (shapes fixed in this plan)
- **Files:** `web/lib/rassed-forecast.ts` (new), `web/lib/rassed-ask.ts` (new), `web/messages/fr.json`,
  `web/messages/ar.json`, `web/tests/rassed-forecast.test.ts` (new), `web/tests/rassed-ask.test.ts` (new).
- **Change:** TS types mirroring `ZoneForecasts`, `ZoneForecast`, `ForecastRange`, `AskAnswer`,
  `MetricInfo`, `AskFilters`, `GovernorateRef`; hand-written validators `parseForecast(raw): ZoneForecasts | null`
  and `parseAskAnswer(raw): AskAnswer | null` in the style of `web/lib/rassed-phase-two.ts` (unknown status
  or metric id -> `null`); `ASK_MAX = 500` and `cleanAskQuestion(raw): string | "empty" | "too_long"`;
  `metricText(metric, locale)` picking `name_*`, `definition_*`, `unit_*`. Messages, same keys in both files,
  every Arabic value containing Arabic script (P10/P50/P90 written with an Arabic gloss):
  `charts.forecast` = `title, lede, governorate, zone, unlocated, unset, openLots, forecastLots, notForecast,
  reasons.not_open, reasons.expired, reasons.missing_dates, reasons.out_of_order, p10, p50, p90, thin,
  noOpenLots, noForecast, empty, method, unavailableTitle, unavailableBody, loading`; top-level `askData` =
  `title, lede, label, placeholder, submit, pending, example, value, definition, asOf, filters, filterNames.governorate,
  filterNames.zone, filterNames.procedure, filterNames.step, filterNames.period, available, governorates,
  observed, status.no_data, status.out_of_scope, status.unknown_place, status.ambiguous,
  status.unsupported_filter, status.restricted, errors.empty, errors.tooLong, errors.unavailable,
  errors.forbidden`. Insert `forecast` inside `charts` after `phaseTwo` (fr.json/ar.json line 663 block) and
  `askData` after `assistant` (line 764 block). Step names reuse the existing `status.*` keys; the simulé
  badge reuses `charts.simulated`, the restricted note `charts.restricted`.
- **Tests:** validators accept the plan's shapes, reject an unknown status and a non-ISO date;
  `cleanAskQuestion` at 500 and 501 characters and whitespace-only; `web/tests/i18n.test.ts` stays green.
- **Done when:** `cd web && npx vitest run && npm run typecheck` is green.

### W2: forecast section

- **Module:** `web/`
- **Depends on:** W1
- **Files:** `web/components/rassed/forecast-section.tsx` (new), `web/components/rassed/forecast-view.tsx`
  (new), `web/tests/forecast-view.test.tsx` (new).
- **Change:** `ForecastSection({query, raw})`, async server component like `phase-two-section.tsx`:
  `apiGet<unknown>("/dashboard/rassed/forecast?" + query)`, `parseForecast`, `ApiUnavailable` -> `null`.
  `ForecastView` (server-renderable, no `"use client"`): a table per zone with governorate, zone,
  open lots, forecast lots, not forecast with reasons, P10/P50/P90 dates formatted with the locale, the
  `charts.simulated` badge and `thin` line when `simulated`; `charts.restricted` when restricted; `empty` when
  no zone; `noOpenLots` / `noForecast` per row; method line with runs and seed. Logical CSS properties only
  (RTL).
- **Tests:** render with `web/tests/phase-two-render.tsx` in fr and ar: simulé badge shown only when
  `simulated`; restricted payload shows no date; empty zone row shows `noOpenLots`.
- **Done when:** `cd web && npx vitest run tests/forecast-view.test.tsx && npm run typecheck` is green.

### W3: ask-the-data box

- **Module:** `web/`
- **Depends on:** W1
- **Files:** `web/app/[locale]/(rassed)/rassed/ask-data-actions.ts` (new),
  `web/app/[locale]/(rassed)/rassed/ask-data-form.tsx` (new), `web/app/[locale]/(rassed)/rassed/ask-data-answer.tsx`
  (new), `web/tests/ask-data-actions.test.ts` (new), `web/tests/ask-data-answer.test.tsx` (new).
- **Change:** server action `askData(previous, form)` (`"use server"`): `cleanAskQuestion`,
  `apiPost<unknown>("/dashboard/rassed/ask", {question})`, `parseAskAnswer`, errors mapped to
  `errors.*` (403 -> forbidden, 0 or 5xx -> unavailable). `AskDataForm` (`"use client"`, `useActionState`,
  as `legal/ask-form.tsx`). `AskDataAnswer`: the value with the metric unit, the definition, `asOf`, the
  applied filters, the label (`observed` or `charts.simulated`), the forecast range when present; for the
  other statuses the status message plus the available metrics (name and definition), and the governorate
  list on `unknown_place`. The answer component prints only fields from the payload: it never builds a number.
- **Tests:** action maps 403/0/500 and a malformed payload; answer renders the value and definition in fr and
  ar, renders the metric list and no number for `out_of_scope`, and the governorates for `unknown_place`.
  Follow `web/tests/briefing-actions.test.ts` and `web/tests/briefing-form.test.tsx`.
- **Done when:** `cd web && npx vitest run tests/ask-data-actions.test.ts tests/ask-data-answer.test.tsx && npm run typecheck`
  is green.

### W4: page wiring

- **Module:** `web/`
- **Depends on:** W2, W3
- **Files:** `web/app/[locale]/(rassed)/rassed/page.tsx` (lines 1-10 imports, 40-72 body),
  `web/tests/rassed-page.test.ts` (the Suspense assertion near line 28).
- **Change:** render `<AskDataForm locale={locale} />` after the `Ledger` (line 45) and a second
  `<Suspense fallback={<p role="status">{tCharts("forecast.loading")}</p>}><ForecastSection query={query}
  raw={raw} /></Suspense>` after the phase 2 section (lines 69-71). Update the page test: exactly two
  `<Suspense` (phase 2 and forecast, both streamed because both may simulate), the dashboard marker still
  once, `/dashboard/rassed` still fetched.
- **Done when:** `cd web && npx vitest run && npm run typecheck && npm run build` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U0, U1, U2, W1 | No dependency. Files: insights `adapters/http.py`; proc_or `contract.py`, `forecast.py`, test; insights `contract.py`, one test; web libs, messages, two tests. No overlap |
| 2 | U3a, U3b, U4, W2, W3 | U3a/U3b need U2's models, U4 needs U1 and U2, W2/W3 need W1. Each owns only new files |
| 3 | U5, W4 | U5 needs U3a, U3b, U4; W4 needs W2, W3. Disjoint (insights vs web) |
| 4 | U6 | Needs U0 (same `http.py`) and U5; owns `access.py`, `test_access.py` |

Shared files and their single owner: `insights/adapters/http.py` U0 then U6 (ordered); `proc_or/contract.py`
U1; `insights/contract.py` U2; `app/access.py`, `app/tests/test_access.py` U6; `web/messages/*.json` W1;
`page.tsx` W4. Not touched: `app/api.py` (the insights router is already included, `app/api.py:26`, `:82-86`),
`app/worker.py` (in use by the parallel #35 build), `pyproject.toml`, `package.json`, any migration folder.

## Test strategy

- Three points of truth: the Approach rules R1-R11 and the metric table are the spec; each rule names its
  test above; the done-when tests compute the expected count by a direct comprehension over the fixture,
  not by calling `ask_metrics`.
- Commands, from `platform/`: `lint-imports`, `pytest modules/proc_or modules/insights app -q`, then
  `pytest -q`. From `web/`: `npx vitest run`, `npm run typecheck`, `npm run build`.
- No test needs AFI data: lots come from the existing `lot(...)` builders and `InMemoryRepository`; the
  session-wide synthetic dataset (`platform/conftest.py`) is unaffected. No `afi_data` test is added.
- Monte Carlo tests fix `seed=42` and lower `n_runs` (500) for speed; assertions are on labels, counts,
  `None`-ness and orderings, plus equality across two runs, never on a hard-coded date that a change of
  bootstrap would move.
- Manual / browser: the forecast table and the ask box in fr and ar at narrow width (RTL), and a non-risk
  role (`evaluation_member`) seeing "restricted".

## Edge cases

- Exactly 4 vs 5 historical cases on a remaining step (U1, U4); a thin step already passed (U1).
- A lot exactly on its J120 day (not late, still forecast) vs one day after (late, `expired` skip).
- A lot exactly on `j120_minus_45` (near J120) vs the day before.
- An empty zone (only signed lots), a zone filter matching nothing, a group with an empty id list.
- Missing `opening`, a gap between dated steps, out-of-order dates, equal consecutive dates.
- One tender with several lots (tenders vs lots counts).
- A governorate known but with no lot (answers 0); an unknown governorate in French and Arabic (list, no
  number); two governorates (ambiguous); a lot whose governorate text resolves to nothing (never counted).
- Arabic proclitic `بصفاقس`; uppercase or accented French; `à ce jour` not taken for a place.
- A question with no metric word; a risk metric asked by a non-risk reader; a mean with no case.
- A question of 500 vs 501 characters; whitespace only.
- Known limitation: an unknown Arabic place attached with a proclitic and no `في` / `ولاية` (`بباريس`) is not
  detected; the answer then states its applied filters (no governorate), so the reader sees no place was used.

## Project rules

- **Numbers from code.** Every count, mean and date comes from `ask_metrics` or `proc_or`; no model is
  called (R6, AST test). The web prints payload fields only.
- **Humans decide.** Read-only views; nothing is awarded, approved, signed, notified or paid.
- **Data protection.** No data leaves the platform; no model call at all; the question is not logged (R11).
- **Citations.** Not touched: no legal statement. Metric definitions are labelled computed facts.
- **Simulé.** Thin forecasts carry "simulé" (R2); counts carry `OBSERVED`.
- **Languages.** Definitions and messages in French and Arabic; RTL from the existing layout; i18n parity
  test.
- **Module boundaries.** insights imports `proc_or.contract`, `proc_contracts.contract`,
  `language.contract`, `identity.contract` only; proc_or imports nothing new.

## Interaction surface

- `proc_or.contract`: additive; existing consumers (`insights/dashboard_context.py`, `dashboard_plan.py`,
  `dashboard_phase2.py`, `proc_assistant`, `proc_drafts`) unchanged.
- `insights.contract`: additive; `DashboardFilters`, `RassedDashboard`, `PhaseTwoCharts` and the
  `HeadingKey` literal unchanged, so `web/tests/dashboard-messages.test.ts` is unaffected.
- Routes: two new rows in POLICY (`app/access.py:120-122` block) and `LITERAL_MATRIX`
  (`app/tests/test_access.py:297-299` block); parametrised access tests pick them up. U0 restores two
  handlers that `web/components/rassed/phase-two-section.tsx:21` and the Dalila insights page already call.
- Roles: `READ_TENDERS` reach both routes; `RISK_READERS` get the forecast and the two risk metrics; others
  get `restricted`. `legal_admin`, Dalila roles: 403.
- Events, jobs, schema: none. No table, no migration, no worker task (no conflict with #35 on
  `app/worker.py`).
- Screens: the Rassed dashboard page gains the ask box and a streamed forecast section, fr and ar.
- Performance: the forecast simulates only the selected open lots, once per lot, at `n_runs = 10_000`
  (same cost as the dashboard's risk band); it runs only for risk readers and in its own streamed section.

## Risks and open questions

- Non-blocking: **`late_tenders` visibility.** Assumed visible to every dashboard reader because it is the
  observed J120 expiry already shown on the dashboard; `near_j120_lots` and the forecast are gated. If the
  ruling's "J120" is meant to cover expiry too, add `late_tenders` to the risk set (one line in
  `ask_metrics.CATALOGUE`, one test changes).
- Non-blocking: **French zone names.** No list of AFI zones exists in French or Arabic; zones are matched
  against the Arabic values in the data, and French zone questions resolve only through `ZONE_ALIASES`,
  shipped empty. Governorates are fully covered in both languages. Filling the aliases needs a validated
  list (AFI, or its public zone list).
- Non-blocking: **Everything is "simulé" on real data**, because AFI has no signature dates (R2). This is the
  rule applied honestly, not a defect.
- Non-blocking: **Base is red.** PR #253 (a `web/lib/drafts.ts` parse error and two `proc_drafts`
  migration heads) is open; U0 fixes the two missing insights handlers. The dispatcher fetches again before
  pushing; if main has fixed `http.py` by then, U0 is dropped on rebase.
- Open blocker issues: none (#77 closed, PR #240 merged into the base).

## Verification

1. From `platform/`: `lint-imports`, `pytest -q`. From `web/`: `npx vitest run`, `npm run typecheck`,
   `npm run build`.
2. `docker compose up`; sign in as `procurement_officer`; on `/fr/rassed` ask "combien d'appels d'offres en
   retard à Sfax ?" and see a number, its definition and the as-of date; on `/ar/rassed` ask the Arabic
   question and see the same number; the forecast table lists zones with P10/P50/P90 and "simulé". Sign in
   as `evaluation_member`: the late count answers, "lots proches de J120" says restricted, the forecast
   section says restricted. Ask "combien d'appels d'offres en retard à Paris ?": the list of governorates,
   no number.
3. Regression signals: `/dashboard/rassed` payload changed, the phase 2 section failing again, the access
   matrix test failing.

## Out of scope

- A model-based closed choice for metrics (pattern noted in the Approach; a follow-up if parsing proves too
  narrow).
- Per-procedure or per-zone duration histories (proc_or pools durations across the portfolio).
- Changing the dashboard's own filters (no governorate or step filter added to `DashboardFilters`).
- The evaluation set for the question parser (tracked under ops, as the issue says).
- Voice access to "ask the data".

## Design review

Left for the Codex audit and red team (`gpt-6.1-sol`, effort `max`).

- **Audit verdict:**
- **Red team verdict:**
- **Raised and fixed:**
- **Raised and rejected:**
- **Could not be checked:**
