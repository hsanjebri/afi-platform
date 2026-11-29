# Rassed: completion forecast and ask the data

- **Issue:** #78 (labels `features`, `rassed`, `wave-3`; milestone Phase 2)
- **Status:** Revised after Codex audit rounds 1 and 2; round 2 closed by the binding ruling on the issue
  (no third Codex round); ready for `/implement-plan`
- **Kind / product:** features · rassed
- **Base:** `origin/main` at `8c57dc2` (includes #77's PR #240, and PR #253, which restored the insights
  handlers and fixed the drafts parse error and the migration heads). Line numbers were checked at
  `79e5906`; since then only `insights/adapters/http.py` (now lines 1-75), `language/contract.py`
  (`normalize_arabic` now at line 132), `web/lib/drafts.ts`, one `proc_drafts` migration, a migrations test
  and unrelated inference and language files changed among the files this plan cites or depends on.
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
- `platform/modules/insights/adapters/http.py:1-75` holds `GET /dashboard/rassed` (`:22`),
  `GET /dashboard/dalila` (`:42`) and `GET /dashboard/rassed/phase-two` (`:58`), restored on main by
  commit `7b64097` (PR #253) after `1cd73a0` had dropped the last two.

**app / access**

- `platform/app/access.py:120-122` dashboard POLICY rows, `READ_TENDERS` (`access.py:17`).
- `platform/app/tests/test_access.py:229-322` `LITERAL_MATRIX`; `:297-299` dashboard rows;
  `:329-334` `test_literal_matrix_equals_policy` (`len(LITERAL_MATRIX) == len(POLICY)` plus set and per-key
  equality); `:72-77` `test_policy_covers_every_route_exactly`.

**Prior art reused**

- `platform/modules/language/contract.py:132` `normalize_arabic(text)` (contract-safe import).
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
  equal dates are allowed) > `inconsistent` (the status does not match its dates: the step the status
  implies has no date, or a later step has one; implied steps: `published` and `opened` -> `opening`,
  `under_evaluation` -> `sent_for_evaluation`, `evaluated` -> `evaluation_report`, `at_commission` ->
  `commission_submission`, `approved_waiting_signature` -> `board_date`; the same reading as
  `derive_status`, `proc_contracts/service.py:118-135`; or a simulation result without a `signature_date`
  entry) > `simulation_error` (any exception raised while simulating that lot). Skipped lots are counted,
  never guessed.
- **R1b Bad data never crashes the forecast, whatever the cause (ruling after round 2):** each lot's
  classification, `lot_uniforms` and `simulate_lot` run inside one per-lot guard (`try` / `except
  Exception`); an exception makes that lot `simulation_error`, and the rest of its group is still forecast.
  The result is checked before use, never indexed blindly. The only exceptions `completion_forecast` raises
  are R5's input errors, checked before any lot is simulated. Nothing about the failing lot is logged beyond
  its id and the exception type.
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

**2. Ask the data (insights).** Deterministic only: **no model is used.** The full-coverage phrase parser covers the
ruling's done-when in both languages, and the closed-choice model would add a local runtime dependency and
a failure mode for no gain at this scope. If a later issue wants it, `proc_legal_assistant/notes.py` is the
pattern (choice among `MetricId` values only, local task, reply text never read).

The fixed catalogue (`insights/ask_catalogue.py`, computed by `insights/ask_metrics.py`), with French and
Arabic name, definition, unit and recognising phrases written in code:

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

**Reading the question: the whole question must be understood (ruling after audit round 1).**

- **Tokens.** The question is folded (`ask_text.fold`: NFKC, casefold, French accents removed,
  `normalize_arabic`, apostrophes to spaces, tatweel removed, Arabic-Indic digits to ASCII) and cut into
  tokens on anything that is not a letter or a digit; `j120` / `j-120` / `J 120` become one token `j120`.
- **Arabic prefixes.** A token is matched through its variants, tried in this order: as written; without a
  leading `ال`; without a leading `في`, `و` or `ف`, then `ب`, `ل` or `ك`, then `ال` (`لل` counts as `ل` +
  `ال`), every variant keeping at least two letters. Vocabulary terms are stored in the same folded form
  without `ال`. The as-written variant wins over a stripped one, so `باجة` stays Béja and `بباجة` is Béja
  too. `في` written as its own word is a function word.
- **Coverage.** Every token must be consumed by exactly one of: a metric phrase, a filter term
  (governorate, zone, procedure, step, period), a no-op phrase (`ce jour`, `aujourd hui`, `actuellement`,
  `حاليا`, `الان`), or a fixed function word (`ask_vocab.FUNCTION_WORDS_FR` / `_AR`: interrogatives,
  articles, prepositions, auxiliaries such as `combien, de, d, des, du, le, la, les, l, y, a, t, il, est,
  sont, en, au, aux, dans, pour, quel, quelle, nombre, كم, عدد, هل, هو, هي, في, من, على, الى, التي,
  يوجد, توجد, هناك, قداش`, and `ما` **only as the first word** of the question). **Any token left over means the question is not answered**: status `unknown_place` when every
  leftover token directly follows a place word (`a` (à), `au`, `aux`, `dans`, `gouvernorat`, `region`,
  `wilaya`, `ville`, `zone`, `في`, `ولايه`, `منطقه`), otherwise `not_understood`; both carry the leftover
  terms as written, the reader's available metrics, the 24 governorates, and no number.
- **Any negation means no number (ruling after round 2).** A fixed list of negation and exclusion words,
  anywhere in the question, gives `not_understood` with the metric list, the negation word(s) in
  `unknown_terms`, and no number, before any other check: French `ne`, `n` (from `n'`), `pas`, `sans`,
  `sauf`, `hors`, `excepte` (folded `excepté`), `non`, `aucun`, `aucune`, `ni`; Arabic `لا`, `ليس`, `ليست`,
  `غير`, `بدون`, `عدا`, `باستثناء`, `سوى`, `لم`, `لن`, and `ما` in any position except the first word.
  Every variant of a token is checked (so `وبدون`, `بغير` count). Negation words are never function words
  and never part of a phrase.
- **Metric phrases, not keywords.** A metric is recognised only by one of its phrases, stored in
  `ask_catalogue.py` next to its definition. Phrases are matched on the token sequence with function words
  skipped, as contiguous runs. `late_tenders` needs a tender noun and a lateness word together
  (`appels offres retard`, `ao retard`, `marches retard`, `طلبات عروض متاخره`, `طلب عروض متاخر`,
  `صفقات متاخره`, with singular and plural forms); `retard` alone, `retards de paiement`,
  `factures en retard` are not phrases, and their extra words are leftovers. A tender noun with a step term
  and no other metric phrase is `open_tenders` at that step; a tender noun alone is a leftover (all tenders
  or open ones is not decided for the reader).
- **Never a guess on places.** A token or span matching two different vocabulary entries at the same
  variant rank (a governorate and a zone, two zones, a zone and a procedure) gives `ambiguous` with the
  candidates, unless the word right before it is `zone` / `منطقه` (then the zone) or `gouvernorat` /
  `ولايه` (then the governorate).
- **A zone is a place inside a governorate (ruling after round 2).** A zone is identified by
  `ZoneRef(governorate, governorate_text, zone)`: the governorate's code when the lot's governorate text
  resolves (`geo.resolve_governorate`), otherwise the raw governorate text, plus the zone value. One zone name
  carried by lots of two governorates gives two `ZoneRef`s; a question naming that zone is `ambiguous`
  unless it also names a governorate that leaves exactly one of them. A named governorate that leaves none
  is `ambiguous` too, with the zone's real governorates as candidates. Lots of two governorates are never
  counted under one zone name. Two different governorates, zones, procedures, steps or periods named,
  or two different metric phrases, also give `ambiguous`.

Rules (each has a test):

- **R6 Numbers from code:** every number in an `AskAnswer` is computed by `ask_metrics`; the `insights.ask*`
  modules import neither `modules.inference` nor `modules.agent` (AST test).
- **R7 Never a guess:** a number is returned only when exactly one metric phrase is found, every token is
  consumed, nothing is ambiguous, every parsed filter is accepted by the metric, and a risk metric is asked
  by a risk reader. Otherwise the status is `not_understood`, `unknown_place`, `ambiguous`, `out_of_scope`
  (no metric phrase and no leftover, e.g. "combien à Sfax ?"), `unsupported_filter` or `restricted`, with
  `value=None`, `lots=None`, `forecast=None`, and `available_metrics` always filled.
- **R8 Permissions:** a reader outside `RISK_READERS` never receives `near_j120_lots` or
  `completion_forecast` in `available_metrics`, and asking for one gives `restricted` with `value=None`
  and `forecast=None`; no simulation runs.
- **R9 Every answer carries** `metric` (with its definitions), `filters` as applied, `as_of`, and `label`
  (`OBSERVED` for counts and means, the forecast's label for the forecast).
- **R10 Zero is an answer:** a known governorate with no matching lot answers `0` (status `answered`), not
  `no_data`. `no_data` is only for a mean with no case or a forecast with no forecast lot.
- **R11 The question is never logged or stored:** no log record contains the question text (caplog test).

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
ForecastSkip = Literal["not_open", "expired", "missing_dates", "out_of_order", "inconsistent",
                       "simulation_error"]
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
AskStatus = Literal["answered", "no_data", "out_of_scope", "not_understood", "unknown_place", "ambiguous",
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

class ZoneRef(BaseModel):
    zone: str
    governorate: GovernorateRef | None          # when the lots' governorate text resolves
    governorate_text: str | None                # raw text otherwise (None: lots carry no governorate)

class AskFilters(BaseModel):
    governorate: GovernorateRef | None = None
    zone: ZoneRef | None = None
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
    unknown_terms: list[str] = []               # leftover tokens, as written
    candidates: list[str] = []
    available_metrics: list[MetricInfo]         # always, filtered to the reader
    governorates: list[GovernorateRef] = []     # filled on unknown_place and not_understood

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

### U0: dropped

The two dashboard handlers this unit restored are back on main (`7b64097`, PR #253); checked at the round 1
rebase. Nothing to do.

### U1: proc_or completion forecast

- **Module:** `platform/modules/proc_or`
- **Depends on:** none
- **Files:** `modules/proc_or/contract.py` (insert after line 151 and after line 427),
  `modules/proc_or/forecast.py` (new), `modules/proc_or/tests/test_forecast.py` (new).
- **Change:** the contract shapes above. `forecast.completion_forecast`: `s = settings or ORSettings()`;
  validate ids (R5); `ctx = service.build_context(s, lots=lots, plan=[], as_of=as_of)`; for each distinct
  id, classify per R1 (implement the gap, order and status checks in `forecast.py`, do not change
  `lot_state` or `simulate_lot`); simulate each remaining lot once with `lot_uniforms(lot, s.seed, s.n_runs)`
  and `simulate_lot(lot, ctx.as_of, ctx.settings, ctx.samples, ctx.cal, u)`, classification and simulation
  together inside the per-lot guard of R1b (`except Exception` -> `simulation_error`); a `None` result is
  `missing_dates`, a result without `"signature_date"` in `days` is `inconsistent`; keep
  `days["signature_date"]` (cache per lot, a lot may sit in several groups); per group, `np.max` across its
  forecast lots' arrays, `np.quantile(arr, [0.1, 0.5, 0.9], method="lower")`, date =
  `as_of + timedelta(days=int(q))`; thin per R2 from `ctx.samples` and `THIN_SAMPLES`;
  `observed_samples = {step: len(arr)}`.
- **Hand-computed oracle** (ruling 5; derived from `simulate.py:70-124`). Settings
  `ORSettings(n_runs=20_000, seed=42, use_session_calendars=False, signature_delay_days=(3, 3))`, so
  `Calendars.from_settings` returns `None` (`simulate.py:24-26`) and every step is a plain bootstrap draw.
  History: five signed lots of five distinct tenders, all seven dates in the past, the
  `commission_submission -> board_date` gap being 5 days for one lot and 25 days for four, every other gap
  positive. Open lot A: status `at_commission`, dates up to `commission_submission` set to `as_of` exactly,
  `j120` far ahead. Then `board_date` is in progress with elapsed 0, draws 5 (probability 1/5) or 25 (4/5),
  and `signature_date` adds exactly 3 days (`simulate.py:88-90`): lot A finishes at `as_of + 8` or
  `as_of + 28`. Lot B: same shape, another tender number (independent draws).
- **Tests** (`test_forecast.py`; lots built with `modules/proc_or/tests/helpers.py` `lot(n, status, ...)`
  and explicit dates):
  - `test_oracle_single_lot`: group `{A}` gives `p10 == as_of + 8`, `p50 == p90 == as_of + 28`.
  - `test_oracle_group_is_quantile_of_run_maximum`: group `{A, B}` gives `p10 == p50 == p90 == as_of + 28`,
    because both lots draw 5 only with probability 1/25 < 0.10. Taking the maximum of the per-lot quantiles
    would give `p10 == as_of + 8`, so this test separates the two methods.
  - Sample counting follows `durations.py:24-25`: a transition counts only when **both** its dates are
    present, so removing one date removes the samples on both sides of it.
  - `test_five_cases_per_step_is_not_simulated`: the oracle history (5 samples for `board_date` and
    `signature_date`): `simulated is False`, `label is None`, `thin_steps == []`.
  - `test_four_cases_on_one_step_is_simulated`: drop `commission_submission` (not `board_date`) from one
    history lot whose board gap is 25 days. That removes one `commission_submission` sample (not a remaining
    step of lot A) and one `board_date` sample; `signature_date` keeps 5. Assert
    `observed_samples["board_date"] == 4`, `observed_samples["signature_date"] == 5`, `simulated is True`,
    `label == "simulé"`, `thin_steps == ["board_date"]`.
  - `test_thin_step_already_passed_does_not_label`: thin `sent_for_evaluation` while the open lot is past it.
  - `test_missing_opening_is_not_forecast`, `test_gap_between_dated_steps_is_not_forecast`
    (`sent_for_evaluation` missing, `evaluation_report` set), `test_out_of_order_dates_are_not_forecast`
    (`evaluation_report` one day before `sent_for_evaluation`), `test_equal_consecutive_dates_are_forecast`.
  - `test_open_status_with_signature_date_is_not_forecast_and_zone_still_forecast` (ruling 6): group
    `{A, C}` where C has status `at_commission` and ordered dates through `signature_date`: no exception,
    `not_forecast == {"inconsistent": 1}`, `forecast_lots == 1`, and the quantiles equal `test_oracle_single_lot`.
  - `test_approved_waiting_signature_without_board_date_is_inconsistent` (ruling after round 2): status
    `approved_waiting_signature`, contiguous ordered dates through `commission_submission`, no `board_date`:
    counted `inconsistent`, the rest of the group forecast; and `test_status_behind_its_dates_is_inconsistent`
    (status `opened` with `board_date` set).
  - `test_lot_raising_inside_simulation_is_counted` (ruling after round 2): lot `n=-1`, otherwise eligible,
    so `lot_uniforms` raises `ValueError`: no exception escapes, `not_forecast == {"simulation_error": 1}`,
    the group's other lot A is forecast with the oracle dates; a second case monkeypatches `simulate_lot` to
    raise `RuntimeError` for one id.
  - `test_expired_and_not_open_are_counted_apart`: a lot one day past J120 is `expired`, a lot exactly on
    J120 is forecast, a signed lot is `not_open`; a signed lot with no opening is `not_open` (precedence).
  - `test_empty_group_has_no_dates`: a group whose only lot is skipped, and a group with an empty id list,
    have `forecast_lots == 0` and all quantiles `None`.
  - `test_same_seed_same_result_any_order`: groups and ids shuffled, identical output.
  - `test_unknown_or_repeated_id_raises`, `test_too_many_lots_raises` (1001 ids).
- **Done when:** `pytest modules/proc_or -q` is green and `lint-imports` passes.

### U2: insights contract and text folding

- **Module:** `platform/modules/insights`
- **Depends on:** none
- **Files:** `modules/insights/contract.py` (models after line 368, functions after line 499),
  `modules/insights/ask_text.py` (new), `modules/insights/tests/test_ask_contract.py` (new),
  `modules/insights/tests/test_ask_text.py` (new).
- **Change:** exactly the insights shapes above. Functions delegate lazily to `dashboard_forecast` (U4) and
  `ask` (U5), which do not exist yet; the lazy import keeps `contract.py` importable. `ask_text.py`, pure:

  ```python
  @dataclass(frozen=True)
  class Token:
      written: str                     # as the person typed it
      folded: str
      variants: tuple[str, ...]        # matching order, as written first (Approach, "Arabic prefixes")

  def fold(text: str) -> str: ...
  def tokens(text: str) -> list[Token]: ...
  def variants(folded: str) -> tuple[str, ...]: ...
  def term(text: str) -> tuple[str, ...]   # a vocabulary entry: folded tokens, leading ال removed
  ```

  `fold` uses `normalize_arabic` from `modules.language.contract`.
- **Tests:** `test_ask_contract.py`: `test_ask_request_bounds` (empty and 501 characters rejected, 500
  accepted); `test_answer_defaults_carry_no_number`; `test_metric_ids_closed` (exactly five ids).
  `test_ask_text.py`: `test_arabic_acceptance_tokens` (the tokens of "كم عدد طلبات العروض المتأخرة في صفاقس ؟"
  are `كم, عدد, طلبات, العروض, المتاخره, في, صفاقس`, and the variants of `المتاخره` include `متاخره`);
  `test_prefix_combinations` (`وبصفاقس`, `بالصفاقس`, `لصفاقس`, `فصفاقس`, `فيصفاقس` all have `صفاقس` among
  their variants); `test_as_written_first_and_two_letters_kept` (`باجه` first variant is `باجه`; no variant
  shorter than two letters); `test_french_accents_and_apostrophes` (`d’offres` gives `d`, `offres`; `Médenine`
  folds to `medenine`); `test_j120_token` (`J120`, `j-120`, `J 120`).
- **Done when:** `pytest modules/insights/tests/test_ask_contract.py modules/insights/tests/test_ask_text.py modules/insights/tests/test_contract.py -q`
  is green.

### U3a: governorates in French and Arabic

- **Module:** `platform/modules/insights`
- **Depends on:** U2 (`GovernorateRef`, `ask_text`)
- **Files:** `modules/insights/geo.py` (new), `modules/insights/tests/test_geo.py` (new).
- **Change:** `GOVERNORATES: tuple[GovernorateRef, ...]`, the 24 entries copied from
  `modules/dalila_tools/config/governorates.yaml` (code, fr, ar), with a comment that the list is public
  geography and the dalila file stays the evidence. `ALIASES: dict[int, tuple[str, ...]]` for spelling
  variants (`Beja`, `Kef`, `Le Kef`, `Gabes`, `Medenine`, `Kebili`, `Manouba`, `La Manouba`, `Ben Arous`,
  `Sidi Bouzid`; Arabic forms with and without `ال`). `governorate_terms() -> list[tuple[tuple[str, ...], int]]`
  (`ask_text.term` of each name and alias, code), longest first. `resolve_governorate(value: str | None) ->
  int | None` for lot text: `fold`, drop a leading `ولايه` or `gouvernorat de`, exact match on a term.
  `by_code(code) -> GovernorateRef`. `ZONE_ALIASES: tuple[tuple[str, str], ...] = ()` (French zone name,
  Arabic zone value), empty and marked to_confirm.
- **Tests:** `test_twenty_four_unique_codes`; `test_no_term_shared_by_two_governorates`;
  `test_resolves_arabic_french_and_variants` (`صفاقس`, `ولاية صفاقس`, `Sfax`, `SFAX`, `sfax ` give Sfax's code;
  `Le Kef` and `الكاف` agree); `test_unknown_value_resolves_to_none` (`Paris`, empty, `None`).
- **Done when:** `pytest modules/insights/tests/test_geo.py -q` is green.

### U3b: metric phrases and the full-coverage parser

- **Module:** `platform/modules/insights`
- **Depends on:** U2 (`MetricId`, `StageStep`, `MetricInfo`, `ask_text`)
- **Files:** `modules/insights/ask_catalogue.py` (new), `modules/insights/ask_vocab.py` (new),
  `modules/insights/ask_parse.py` (new), `modules/insights/tests/test_ask_parse.py` (new).
- **Change:** `ask_catalogue.py`: `CATALOGUE: tuple[MetricInfo, ...]` (the table in the Approach; French and
  Arabic names, definitions, units "appels d'offres" / "طلبات عروض", "lots" / "أقساط", "jours" / "أيام",
  "dates" / "تواريخ") and `PHRASES: dict[MetricId, tuple[tuple[str, ...], ...]]` beside it, built with
  `ask_text.term` (e.g. late: `appels offres retard`, `appel offres retard`, `ao retard`, `marches retard`,
  `marche retard`, `طلبات عروض متاخره`, `طلب عروض متاخر`, `صفقات متاخره`; open: `appels offres cours`,
  `appels offres ouverts`, `طلبات عروض جاريه`, `طلبات عروض مفتوحه`; near J120: `lots proches j120`,
  `lots j120 proche`, `اقساط قريبه j120`; mean evaluation: `duree moyenne evaluation`,
  `delai moyen evaluation`, `معدل مده تقييم`, `متوسط مده تقييم`; forecast: `prevision achevement`,
  `date fin probable`, `توقع انتهاء`, `موعد انتهاء متوقع`) and `TENDER_NOUNS` (for "noun + step").
  `available(include_risk) -> list[MetricInfo]`. `ask_vocab.py`: function words fr/ar, negations (for a
  test that they are absent from the function words), no-op phrases, place words, zone and governorate
  keywords, step phrases (`evaluation`, `cours evaluation` -> under_evaluation; `commission`, `لدي لجنه` ->
  at_commission; `attente signature`, `انتظار امضاء`, `انتظار توقيع` -> approved_waiting_signature; and so on),
  period phrases (`cette annee`, `هذه سنه`, `ce mois`, `هذا شهر`, a four-digit year, French months and the
  Tunisian Arabic months `جانفي` to `ديسمبر`, optionally followed by a year). `ask_parse.py`:

  ```python
  @dataclass(frozen=True)
  class Vocabulary:
      governorates: tuple[tuple[tuple[str, ...], int], ...]   # (term, code)
      zones: tuple[tuple[tuple[str, ...], ZoneRef], ...]      # (term, zone); a term may repeat
      procedures: tuple[tuple[tuple[str, ...], str], ...]     # (term, nature value)

  @dataclass(frozen=True)
  class Parsed:
      metrics: frozenset[MetricId]
      governorates: frozenset[int]
      zone_terms: tuple[frozenset[ZoneRef], ...]  # per matched zone span, every ZoneRef it names
      procedures: frozenset[str]
      steps: frozenset[StageStep]
      periods: frozenset[tuple[str, str]]       # (start, end) YYYY-MM
      leftovers: tuple[str, ...]                # unconsumed tokens, as written
      leftovers_after_place_word: bool          # every leftover follows a place word
      ambiguous: tuple[str, ...]                # candidate labels of a span matching two entries
      negations: tuple[str, ...]                # negation or exclusion words found, as written

  def parse(question: str, vocab: Vocabulary, as_of: date) -> Parsed: ...
  ```

  Matching follows the Approach exactly: longest span first, variants in order, function words skipped
  inside a metric phrase but never consumed as its first token, as-written rank before stripped rank,
  same-rank double match is ambiguous unless a zone or governorate keyword precedes. A month without a year
  takes `as_of`'s year; `cette année` is `YYYY-01..YYYY-12`; `ce mois` is `as_of`'s month. Pure: no I/O.
- **Tests** (vocabulary built inline; zone and nature values are synthetic Arabic phrases, not AFI data).
  Each asserts the full `Parsed`, not one field:
  - `test_french_acceptance_question_as_written` ("combien d'appels d'offres en retard à Sfax ?") and
    `test_arabic_acceptance_question_as_written` ("كم عدد طلبات العروض المتأخرة في صفاقس ؟"):
    `metrics == {"late_tenders"}`, Sfax's code, no leftover, nothing ambiguous.
  - `test_late_payment_is_not_understood_fr` ("combien de retards de paiement à Sfax ?") and `_ar`
    ("كم عدد التأخيرات في الدفع في صفاقس ؟"): no metric, `paiement` / `الدفع` among the leftovers.
  - `test_bare_late_word_is_not_a_metric` ("combien en retard à Sfax ?"), `test_invoices_late_is_leftover`
    ("combien de factures en retard à Sfax ?"), `test_amount_question_is_leftover`
    ("Quel montant total pour les appels d'offres en retard à Sfax ?": leftovers `montant`, `total`).
  - `test_unknown_place_french` ("... en retard à Paris ?": leftovers `("Paris",)`,
    `leftovers_after_place_word is True`), `test_unknown_place_arabic_separate` ("... في باريس"),
    `test_unknown_place_arabic_attached` ("... المتأخرة بباريس": leftover `بباريس`).
  - `test_attached_known_place` ("... المتأخرة بصفاقس" gives Sfax), `test_beja_as_written_and_attached`
    (`باجة` and `بباجة` give Béja).
  - `test_negations_are_found` (parametrised, every word of both lists, plus "كم عدد طلبات العروض التي ما هي
    متأخرة في صفاقس؟", "كم عدد طلبات العروض المتأخرة التي ما هي في صفاقس؟", "appels d'offres en retard sauf à
    Sfax", "combien d'appels d'offres qui ne sont pas en retard à Sfax ?", "... بدون ...", "... وبدون ..."):
    `negations` non-empty; `test_ma_first_word_is_not_a_negation` ("ما هو عدد ...": `negations == ()`).
  - `test_same_zone_name_two_governorates_kept_apart` (vocabulary with one term mapping to two `ZoneRef`s:
    `zone_terms == (frozenset({ref1, ref2}),)`).
  - `test_noop_phrases_are_consumed` ("à ce jour", "حاليا").
  - `test_span_matching_governorate_and_zone_is_ambiguous` (a synthetic zone value whose term equals a
    governorate name) and `test_zone_keyword_disambiguates` ("zone ..." / "منطقة ...").
  - `test_two_metric_phrases_are_both_returned`, `test_two_governorates_are_both_returned` (U5 turns them
    into `ambiguous`).
  - `test_tender_noun_with_step_is_open_tenders` ("combien d'appels d'offres en cours d'évaluation à Sfax ?"),
    `test_tender_noun_alone_is_leftover` ("combien d'appels d'offres à Sfax ?").
  - `test_period_month_and_year` (French and Arabic month names; "en 2026").
  - `test_negations_are_not_function_words` (set intersection is empty; `ما` is handled by position).
- **Done when:** `pytest modules/insights/tests/test_ask_parse.py -q` is green.

### U4: zone forecast view

- **Module:** `platform/modules/insights`
- **Depends on:** U1 (`completion_forecast`), U2 (models)
- **Files:** `modules/insights/dashboard_forecast.py` (new), `modules/insights/tests/test_dashboard_forecast.py`
  (new).
- **Change:** `rassed_forecast(filters, include_risk, as_of=None, settings=None, lots=None)`:
  `validate_filters`; `day = as_of or get_settings().today()`;
  `all_lots = contracts.list_tenders() if lots is None else lots`;
  `selected, undated = select_lots(all_lots, filters)`; group by `(lot.governorate, lot.zone or UNSET)`
  (lots with neither: governorate `None`, zone `UNSET`); if not `include_risk`, return
  `risk_access="restricted"`, `zones=[]`, `n_runs=None`, `seed=None` **without calling proc_or**. Otherwise
  one call `proc_or.completion_forecast({key: [ids of the zone's lots in TIMELINE_STATUSES]}, all_lots, day,
  settings)` and map each `GroupForecast` to `ForecastRange`. Key format: `f"{governorate or ''}\x1f{zone}"`.
  Zones sorted by governorate then zone (Python string order). `ORSettings` default unless a module-level
  `OR_SETTINGS` is set (tests lower `n_runs`, as `dashboard_phase2` does). `thin_threshold` from the result, `None`
  when restricted.
  **Fixtures (ruling after round 2):** insights tests build lots only with
  `modules/insights/tests/dashboard_helpers.py` `lot(...)` (a `TenderLot` from `proc_contracts.contract`)
  and pass them in through the `lots=` parameter of the function under test; they import no module internal
  (no `proc_contracts.service`, no `adapters.memory`), so the import-linter contract
  (`platform/pyproject.toml:85-107`) holds for tests too. The location path through `list_tenders` is
  exercised in U6's app tests only.
- **Tests** (`dashboard_helpers.lot(...)` passed through `lots=`, `OR_SETTINGS` set to U1's oracle
  settings):
  `test_zone_oracle` (one zone holding U1's lots A and B, the history lots signed elsewhere: the zone's
  `p10 == p50 == p90 == as_of + 28`; a second zone holding only A: `p10 == as_of + 8`, `p50 == as_of + 28`);
  `test_restricted_reader_gets_no_zone_and_no_simulation` (monkeypatch `completion_forecast` to raise);
  `test_zone_with_only_signed_lots_has_no_dates` (empty zone: `open_lots == 0`, quantiles `None`);
  `test_zone_filter_matching_nothing_gives_no_zone`; `test_four_vs_five_history_cases_propagates_label`;
  `test_bad_lot_counted_and_zone_still_forecast` (one out-of-order lot and one open lot with a
  `signature_date` beside lot A: `not_forecast == {"out_of_order": 1, "inconsistent": 1}`, dates as the
  oracle); `test_raising_lot_counted_and_zone_still_forecast` (a lot with `n=-1` beside lot A:
  `{"simulation_error": 1}`, oracle dates); `test_same_zone_name_in_two_governorates_stays_two_zones`.
- **Done when:** `pytest modules/insights/tests/test_dashboard_forecast.py -q` is green.

### U5: metric computations and the answer

- **Module:** `platform/modules/insights`
- **Depends on:** U2, U3a, U3b, U4
- **Files:** `modules/insights/ask_metrics.py` (new), `modules/insights/ask.py` (new),
  `modules/insights/tests/test_ask_metrics.py` (new), `modules/insights/tests/test_ask.py` (new).
- **Change:** `ask_metrics.py` (the catalogue and phrases are U3b's `ask_catalogue.py`):
  `select(lots, filters: AskFilters)` applying procedure and period through
  `select_lots(DashboardFilters(start, end, procedure=procedure))`, then governorate by
  `geo.resolve_governorate(lot.governorate) == code`, then the zone by its whole `ZoneRef` (zone value equal
  and governorate code equal, or raw governorate text equal when the ref has no code), then step by
  `lot.status == step`; one pure function
  per metric taking `(lots, as_of)` and returning `(value, lots_counted)`, as defined in the Approach table;
  `forecast_metric(selected, all_lots, as_of, settings)` calling `proc_or.completion_forecast` with one group.
  `ask.py` `answer(question, include_risk, as_of=None, settings=None, lots=None)`: `day`;
  `all_lots = list_tenders() if lots is None else lots`;
  build `Vocabulary` from `geo.governorate_terms()`, the distinct `ZoneRef`s of the lots with a zone (term
  from `ask_text.term(zone)`, plus the term with a leading `منطقه صناعيه` / `zone industrielle` removed when
  at least one token remains, plus `ZONE_ALIASES`; one term may map to several `ZoneRef`s) and the distinct
  `nature` values; `parse`; then in this order: `parsed.negations` -> `not_understood`;
  `parsed.ambiguous`, or more than one metric, governorate, procedure, step or period, or a zone term whose
  `ZoneRef`s are not narrowed to exactly one by the named governorate -> `ambiguous` with `candidates`; leftovers -> `unknown_place` if `leftovers_after_place_word` else `not_understood`
  (with `unknown_terms` and the 24 governorates); no metric -> `out_of_scope`; risk metric and not
  `include_risk` -> `restricted`; a parsed filter the metric does not accept -> `unsupported_filter`; else
  compute. `available_metrics = ask_catalogue.available(include_risk)` on every status. `label` per R9.
  Never log the question.
  **Fixtures (ruling after round 2):** insights tests build lots only with
  `modules/insights/tests/dashboard_helpers.py` `lot(...)` (a `TenderLot` from `proc_contracts.contract`)
  and pass them in through the `lots=` parameter of the function under test; they import no module internal
  (no `proc_contracts.service`, no `adapters.memory`), so the import-linter contract
  (`platform/pyproject.toml:85-107`) holds for tests too. The location path through `list_tenders` is
  exercised in U6's app tests only.
- **Tests** (ruling 5: expected numbers are written as literals computed by hand from a small fixture
  described in a comment, plus, for the done-when, a direct comprehension):
  - `test_ask_metrics.py`, a six-tender fixture whose expected values are worked out in the test's comment:
    `test_late_hand_count` (expected literal, one tender with two expired lots counts once, `lots` literal);
    `test_open_tenders_hand_count` (expected literal; signed, unsuccessful and not-launched lots excluded,
    an expired open lot included); `test_late_boundary_on_j120_day` (on the J120 day not late, the day after
    late); `test_near_j120_hand_count_and_boundary` (on `j120_minus_45` counted, the day before not,
    expired not); `test_avg_evaluation_hand_value` (durations 3, 4 and 8 days give `5.0`; durations 1 and 2
    give `1.5`, half-up; a negative and a future report excluded); `test_avg_evaluation_no_case_is_none`;
    `test_governorate_filter_by_code` (lot texts `صفاقس`, `ولاية صفاقس`, `Sfax` all counted, an
    unresolvable text never counted); `test_step_filter`; `test_period_filter`.
  - `test_ask.py`: `test_done_when_french_equals_direct_count` and `test_done_when_arabic_equals_direct_count`
    (fixture passed through `lots=`; assert the hand literal **and** the
    direct comprehension: status in the six open statuses, `opening` and `j120` set, `as_of > j120`,
    governorate resolving to Sfax, distinct `n`; `status == "answered"`, `metric.id == "late_tenders"`,
    `metric.definition_fr` equal to the catalogue text, `as_of`);
    `test_known_governorate_without_lots_answers_zero`;
    `test_leftovers_get_the_list_and_no_number` (parametrised, fr and ar: "combien de retards de paiement à
    Sfax ?", "كم عدد التأخيرات في الدفع في صفاقس ؟", "combien d'appels d'offres en retard à Paris ?",
    "كم عدد طلبات العروض المتأخرة في باريس ؟", "كم عدد طلبات العروض المتأخرة بباريس ؟",
    "combien de factures en retard à Sfax ?", "Quel montant total pour les appels d'offres en retard à Sfax ?":
    status in `{"unknown_place", "not_understood"}`, `value is None`, `lots is None`, non-empty
    `available_metrics` and `unknown_terms`, 24 governorates);
    `test_out_of_scope_lists_metrics_for_reader` (non-risk list has 3 ids, risk list 5);
    `test_risk_metric_restricted_for_non_risk_reader` (monkeypatch `completion_forecast` to raise; asks the
    near-J120 and forecast phrases for Sfax); `test_unsupported_filter` (mean evaluation with a step);
    `test_two_governorates_ambiguous`; `test_place_matching_two_entries_ambiguous` (a zone value equal to a
    governorate name); `test_same_zone_name_two_governorates_is_ambiguous` (two synthetic zones with the same
    name in two governorates: the zone alone gives `ambiguous` with both candidates and no number; the zone
    with one governorate named answers that governorate's count only, equal to a hand literal);
    `test_negation_gives_no_number` (parametrised: "كم عدد طلبات العروض التي ما هي متأخرة في صفاقس؟",
    "كم عدد طلبات العروض المتأخرة التي ما هي في صفاقس؟", "combien d'appels d'offres en retard sauf à Sfax ?",
    "combien d'appels d'offres qui ne sont pas en retard à Sfax ?": `not_understood`, `value is None`,
    the negation in `unknown_terms`); `test_ma_as_first_word_is_answered` ("ما هو عدد طلبات العروض المتأخرة في
    صفاقس ؟" gives the done-when count); `test_forecast_answer_matches_oracle` (U1's oracle lots placed in Sfax:
    `forecast.p50 == as_of + 28`, `label` from the forecast); `test_question_never_logged` (caplog at DEBUG,
    the question text absent); `test_ask_modules_import_no_model` (AST over `ask.py`, `ask_parse.py`,
    `ask_vocab.py`, `ask_catalogue.py`, `ask_metrics.py`, `ask_text.py`, `geo.py`: no import of
    `modules.inference` or `modules.agent`).
- **Done when:** `pytest modules/insights -q` is green and `lint-imports` passes.

### U6: routes and access

- **Module:** `platform/modules/insights` adapter and `platform/app`
- **Depends on:** U5 (and U4 through U5)
- **Files:** `modules/insights/adapters/http.py` (extend the model import at lines 13-15 with
  `AskAnswer, AskRequest, ZoneForecasts`; append the two handlers after line 75), `app/access.py`
  (two rows after line 122), `app/tests/test_access.py` (two rows after line 299 in `LITERAL_MATRIX`),
  `app/tests/test_api_rassed_forecast.py` (new), `app/tests/test_api_rassed_ask.py` (new).
- **Change:** `GET /dashboard/rassed/forecast`, `response_model=ZoneForecasts`, same five query parameters
  and 401/422 handling as `get_rassed_dashboard`, `include_risk=has_any_role(user, RISK_READERS)`.
  `POST /dashboard/rassed/ask`, body `AskRequest`, `response_model=AskAnswer`, calls
  `contract.ask_data(body.question, include_risk=...)`; `ValueError` -> 422. POLICY rows
  `("GET", "/dashboard/rassed/forecast"): READ_TENDERS` and `("POST", "/dashboard/rassed/ask"): READ_TENDERS`;
  `LITERAL_MATRIX` rows with `_READ`. `len(LITERAL_MATRIX) == len(POLICY)` holds with both 2 larger than on
  the base.
- **Tests:** app tests may use the existing pattern (`app/tests/test_api_rassed_dashboard.py:20-25`:
  `InMemoryRepository`, `_use` monkeypatching `proc_contracts.service.repository`). `list_tenders` replaces
  each lot's `zone` and `governorate` (`proc_contracts/service.py:379-396`, `with_location`): a validated row
  wins as a whole, otherwise `locate(lot.object)`. So each fixture lot gets its place through its `object`
  text, with the markers of `proc_contracts/locations.py:13-14` (`... ولاية صفاقس`,
  `... بالمنطقة الصناعية <name> ...`), or through `repo.add_location(TenderLocation(...))`
  (`adapters/memory.py:90`, fields at `proc_contracts/contract.py:375-395`); both routes at least once, with
  an Arabic and a French governorate text. `test_api_rassed_ask.py`, pattern of
  `app/tests/test_api_rassed_dashboard.py` (`_client`, `_use`):
  `test_done_when_french_route` and `test_done_when_arabic_route` (risk reader and a non-risk reader such as
  `evaluation_member` both get the direct count; the response carries `metric.definition_fr`,
  `metric.definition_ar` and `as_of`); `test_risk_metric_restricted_over_http` (non-risk reader, status
  `restricted`, no `value`, no forecast); `test_unknown_place_over_http_has_no_value` ("... بباريس");
  `test_question_too_long_is_422`; `test_role_outside_read_tenders_is_403`
  (`legal_admin`). `test_api_rassed_forecast.py`: `test_risk_reader_gets_zones`,
  `test_non_risk_reader_gets_restricted_and_no_dates` (no `p10`/`p50`/`p90` key with a value),
  `test_bad_period_is_422`.
- **Done when:** `pytest app -q` is green and `lint-imports` passes.

### W1a: web data types and validators

- **Module:** `web/`
- **Depends on:** none (shapes fixed in this plan)
- **Files:** `web/lib/rassed-forecast.ts` (new), `web/lib/rassed-ask.ts` (new),
  `web/tests/rassed-forecast.test.ts` (new), `web/tests/rassed-ask.test.ts` (new).
- **Change:** TS types mirroring `ZoneForecasts`, `ZoneForecast`, `ForecastRange`, `AskAnswer`,
  `MetricInfo`, `AskFilters`, `ZoneRef`, `GovernorateRef`; hand-written validators `parseForecast(raw): ZoneForecasts | null`
  and `parseAskAnswer(raw): AskAnswer | null` in the style of `web/lib/rassed-phase-two.ts` (unknown status,
  skip reason or metric id -> `null`; a status other than `answered` and `no_data` carrying a `value` ->
  `null`); `ASK_MAX = 500` and `cleanAskQuestion(raw): string | "empty" | "too_long"`;
  `metricText(metric, locale)` picking `name_*`, `definition_*`, `unit_*`.
- **Tests:** validators accept the plan's shapes, reject an unknown status, a non-ISO date, and a
  `not_understood` answer with a value; `cleanAskQuestion` at 500 and 501 characters and whitespace-only.
- **Done when:** `cd web && npx vitest run tests/rassed-forecast.test.ts tests/rassed-ask.test.ts && npm run typecheck`
  is green.

### W1b: web messages

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/messages/fr.json`, `web/messages/ar.json`.
- **Change:** same keys in both files, every Arabic value containing Arabic script (P10/P50/P90 written with
  an Arabic gloss). `charts.forecast` = `title, lede, governorate, zone, unlocated, unset, openLots,
  forecastLots, notForecast, reasons.not_open, reasons.expired, reasons.missing_dates, reasons.out_of_order,
  reasons.inconsistent, reasons.simulation_error, p10, p50, p90, thin, noOpenLots, noForecast, empty, method, unavailableTitle,
  unavailableBody, loading`; top-level `askData` = `title, lede, label, placeholder, submit, pending, example,
  value, definition, asOf, filters, filterNames.governorate, filterNames.zone, filterNames.procedure,
  filterNames.step, filterNames.period, available, governorates, unknownTerms, candidates, observed,
  status.no_data, status.out_of_scope, status.not_understood, status.unknown_place, status.ambiguous,
  status.unsupported_filter, status.restricted, errors.empty, errors.tooLong, errors.unavailable,
  errors.forbidden`. Insert `forecast` inside `charts` after the `phaseTwo` block (line 663 in both files)
  and `askData` after the `assistant` block (line 764). Step names reuse the existing `status.*` keys; the
  simulé badge reuses `charts.simulated`, the restricted note `charts.restricted`.
- **Tests:** `web/tests/i18n.test.ts` (parity, non-empty, Arabic script) stays green.
- **Done when:** `cd web && npx vitest run tests/i18n.test.ts` is green.

### W2: forecast section

- **Module:** `web/`
- **Depends on:** W1a, W1b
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
- **Depends on:** W1a, W1b
- **Files:** `web/app/[locale]/(rassed)/rassed/ask-data-actions.ts` (new),
  `web/app/[locale]/(rassed)/rassed/ask-data-form.tsx` (new), `web/app/[locale]/(rassed)/rassed/ask-data-answer.tsx`
  (new), `web/tests/ask-data-actions.test.ts` (new), `web/tests/ask-data-answer.test.tsx` (new).
- **Change:** server action `askData(previous, form)` (`"use server"`): `cleanAskQuestion`,
  `apiPost<unknown>("/dashboard/rassed/ask", {question})`, `parseAskAnswer`, errors mapped to
  `errors.*` (403 -> forbidden, 0 or 5xx -> unavailable). `AskDataForm` (`"use client"`, `useActionState`,
  as `legal/ask-form.tsx`). `AskDataAnswer`: the value with the metric unit, the definition, `asOf`, the
  applied filters, the label (`observed` or `charts.simulated`), the forecast range when present; for the
  other statuses the status message, the `unknownTerms` or `candidates` when present, the available metrics
  (name and definition), and the governorate list on `unknown_place` and `not_understood`. The answer component prints only fields from the payload: it never builds a number.
- **Tests:** action maps 403/0/500 and a malformed payload; answer renders the value and definition in fr and
  ar, renders the metric list and no number for `out_of_scope` and `not_understood` (the leftover term
  shown as typed), and the governorates for `unknown_place`.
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
| 1 | U1, U2, W1a, W1b | No dependency. Files: proc_or `contract.py`, `forecast.py`, test; insights `contract.py`, `ask_text.py`, two tests; web libs and two tests; the two message files. No overlap |
| 2 | U3a, U3b, U4, W2, W3 | U3a/U3b need U2 (models, `ask_text`), U4 needs U1 and U2, W2/W3 need W1a and W1b. Each owns only new files |
| 3 | U5, W4 | U5 needs U3a, U3b, U4; W4 needs W2, W3. Disjoint (insights vs web) |
| 4 | U6 | Needs U5; owns `insights/adapters/http.py`, `access.py`, `test_access.py` |

Shared files and their single owner: `insights/adapters/http.py` U6; `proc_or/contract.py`
U1; `insights/contract.py` U2; `app/access.py`, `app/tests/test_access.py` U6; `web/messages/*.json` W1b;
`page.tsx` W4. Not touched: `app/api.py` (the insights router is already included, `app/api.py:26`, `:82-86`),
`app/worker.py` (in use by the parallel #35 build), `pyproject.toml`, `package.json`, any migration folder.

## Test strategy

- Three points of truth: the Approach rules R1-R11 and the metric table are the spec; each rule names its
  test above; the done-when tests compute the expected count by a direct comprehension over the fixture,
  not by calling `ask_metrics`.
- Commands, from `platform/`: `lint-imports`, `pytest modules/proc_or modules/insights app -q`, then
  `pytest -q`. From `web/`: `npx vitest run`, `npm run typecheck`, `npm run build`.
- No test needs AFI data: lots come from the existing `lot(...)` builders (passed through `lots=` in
  insights tests, through `InMemoryRepository` in app tests only); the
  session-wide synthetic dataset (`platform/conftest.py`) is unaffected. No `afi_data` test is added.
- Monte Carlo tests fix `seed=42`. The forecast's values are checked against U1's hand-computed oracle
  (two-valued bootstrap, fixed signature delay, no session calendars), whose expected dates follow from
  `simulate.py` by arithmetic and whose quantile-of-maximum case separates the specified method from the
  tempting wrong one. Other forecast tests assert labels, counts, `None`-ness and equality across runs.
- Metric tests compare against literals worked out by hand from small fixtures, plus a direct
  comprehension for the done-when; neither calls `ask_metrics`.
- Parser tests cover the ruling's leftover cases in both languages ("retard de paiement", "en retard à
  Paris", "بباريس"), the round 2 negation sentences, and the Arabic acceptance question as written.
- Insights tests take lots through a `lots=` parameter and import only contracts; the repository and
  location path is tested in `app/tests` only, as the existing dashboard tests do.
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
- Arabic prefixes: `بصفاقس`, `وبالصفاقس`, `المتأخرة` (article kept by `normalize_arabic`); `باجة` kept as
  written; uppercase or accented French; `à ce jour` consumed as a no-op.
- Leftovers in both languages: an unknown place in any form (`à Paris`, `في باريس`, `بباريس`), an unrelated
  qualifier (`de paiement`, `في الدفع`), an unrelated noun (`factures`, `montant total`), a negation.
- A bare lateness word without a tender noun; a tender noun alone; a tender noun with a step.
- One name matching a governorate and a zone (ambiguous unless a zone or governorate word precedes).
- A lot with an open status and a `signature_date`, an `approved_waiting_signature` lot with no
  `board_date`, an `opened` lot with a `board_date` (all `inconsistent`); a lot with `n=-1` whose simulation
  raises (`simulation_error`); in every case the rest of the zone is still forecast.
- Negation anywhere (`pas`, `sauf`, `غير`, `ما` after the first word), `ما` as the first word (answered).
- One zone name in two governorates (ambiguous unless a governorate narrows it to one).
- The four-case thin fixture removes a date that feeds only one remaining step (`durations.py:24-25`).
- A question with no metric phrase; a risk metric asked by a non-risk reader; a mean with no case.
- A question of 500 vs 501 characters; whitespace only.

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
  (`app/tests/test_access.py:297-299` block); parametrised access tests pick them up. The
  phase 2 and Dalila handlers (restored on main) are left untouched; U6 only appends.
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
  ruling's "J120" is meant to cover expiry too, set `risk=True` on `late_tenders` in
  `ask_catalogue.CATALOGUE` (one line, two tests change).
- Non-blocking: **French zone names.** No list of AFI zones exists in French or Arabic; zones are matched
  against the Arabic values in the data, and French zone questions resolve only through `ZONE_ALIASES`,
  shipped empty. Governorates are fully covered in both languages. Filling the aliases needs a validated
  list (AFI, or its public zone list).
- Non-blocking: **Strictness costs some phrasings.** Full coverage refuses any question with a word the
  vocabulary does not know, so some legitimate wordings will get the metric list instead of a number. That
  is the ruling's intended trade; the phrase and function-word lists grow with tests, and the evaluation set
  (tracked under ops) measures the refusal rate.
- Non-blocking: **Everything is "simulé" on real data**, because AFI has no signature dates (R2). This is the
  rule applied honestly, not a defect.
- Base: PR #253 is merged into the base (`0bc08ce`): the drafts parse error, the double migration head
  and the missing insights handlers are fixed on main, so U0 was dropped.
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

### Round 1 (Codex `gpt-6.1-sol`, effort `max`)

- **Audit verdict:** DO NOT IMPLEMENT ("the parser specification permits unsupported questions to receive
  numbers and fails its required Arabic example").
- **Red team verdict:** DO NOT IMPLEMENT ("the parser can answer a different question with a number").
- **Binding ruling after round 1** (posted on the issue): answer only when every content word is accounted
  for; metrics by phrase, not keyword; Arabic prefixes normalized and the acceptance question matched as
  written; unknown places refused in every form and ambiguous places never guessed; independent hand-computed
  oracles; bad data never crashes the forecast; mechanical fixes as raised.

**Raised and fixed**

- *Unknown places silently widen the answer* (audit blocker, red team major). The plan accepted `بباريس`
  going undetected and relied on showing the applied filters. Now the full-coverage rule refuses any
  leftover token, attached prefixes included (`not_understood` / `unknown_place`, no number), and the known
  limitation is removed. Tests: U3b `test_unknown_place_arabic_attached`, U5
  `test_leftovers_get_the_list_and_no_number`, U6 `test_unknown_place_over_http_has_no_value`.
- *A keyword selects an unrelated metric* (audit blocker on "factures en retard", red team blocker on
  "montant total ... en retard"). Metrics are now recognised only by phrases stored next to their
  definitions (`ask_catalogue.PHRASES`), metric precedence is gone (two phrases are `ambiguous`), and the
  extra words are leftovers. Tests: U3b `test_invoices_late_is_leftover`, `test_amount_question_is_leftover`,
  `test_bare_late_word_is_not_a_metric`, `test_late_payment_is_not_understood_fr` / `_ar`.
- *The Arabic acceptance question cannot match* (both, major): `normalize_arabic` keeps `ال`, and prefix
  handling covered places only. Now every token is matched through prefix variants (`ال`, `في`, `و`, `ف`,
  `ب`, `ل`, `ك`, `لل`) defined in `ask_text` (U2), as written first. Tests: U2
  `test_arabic_acceptance_tokens`, U3b `test_arabic_acceptance_question_as_written`, U5 and U6 done-when.
- *An inconsistent status crashes the whole forecast* (red team major, reproduced): an open lot with ordered
  dates through `signature_date` passed R1 and `simulate_lot` returned empty `days`. New skip reason
  `inconsistent`, the result is checked before use (R1b), and the zone is still forecast. Tests: U1
  `test_open_status_with_signature_date_is_not_forecast_and_zone_still_forecast`, U4
  `test_bad_lot_counted_and_zone_still_forecast`.
- *Fixtures lose their locations* (audit major, reproduced): `list_tenders` overwrites `zone` and
  `governorate` (`proc_contracts/service.py:379-396`). Tests that go through the repository now set places
  through `object` text markers or `repo.add_location(...)`; note in U4, U5, U6.
- *Calculation tests lack independent oracles* (audit major): the "group P50 >= lot P50" invariant would pass
  a max-of-quantiles implementation. U1 now has a hand-computed oracle (`as_of + 8` / `as_of + 28`) whose
  two-lot case gives P10 `as_of + 28` only for the quantile of the run maximum; U4 and U5 reuse it. Metric
  tests use hand-worked literals, and `test_open_tenders_hand_count` was added.
- *W1 touched six files* (audit minor): split into W1a (libs, tests) and W1b (messages).
- *Rebase after round 1:* PR #253 merged the restored handlers (`7b64097`); U0 dropped, U6 now extends the
  restored `http.py` (imports at lines 13-15, handlers after line 75), and wave 1 no longer holds U0.
- *Ambiguous places* (ruling 4): the earlier "the governorate wins" tie-break was a guess; a span matching two
  entries is now `ambiguous` unless the person's own word (`zone`, `gouvernorat`, `منطقة`, `ولاية`) decides.

**Raised and rejected**

- None. The plan's earlier position, that displaying the applied filters made an undetected place
  acceptable, was withdrawn rather than defended: it lets a number answer a question that was not asked.

**Could not be checked**

- Both runs: new code, routes, UI, browser and Docker behaviour (not built). The full suite was not run
  because its setup writes synthetic files and may migrate a database; the audit ran focused existing tests
  and `lint-imports` with the conftest disabled, both passing, and found no same-wave file overlap.
- Not re-audited yet: the revised parser rules and the oracle arithmetic (the planner derived the oracle
  from `simulate.py:70-124` and `simulate.py:24-26`; U1 must confirm it against the code, never by printing
  the output and copying it).

### Round 2 (Codex `gpt-6.1-sol`, effort `max`), the last Codex round

- **Audit verdict:** DO NOT IMPLEMENT ("the revised parser still permits numbers answering a different
  question").
- **Red team verdict:** DO NOT IMPLEMENT ("the specified parser can still discard a negation and return a
  count answering the opposite question").
- **Closure:** the decision-maker's "Ruling after audit round 2" on the issue gives each finding a definite
  rule; it closes round 2 **without a third Codex round**. The spec audit after the build checks every rule
  below against its named test.

**Raised and fixed**

- *Arabic negation is discarded* (both, blocker): `ما`, `هي`, `التي` were function words, so "كم عدد طلبات
  العروض التي ما هي متأخرة في صفاقس؟" would have returned the positive late count. Now a fixed negation and
  exclusion list (fr and ar, `ما` anywhere but the first word) gives `not_understood` and no number before
  any other check, and `ما` left the function words. Tests: U3b `test_negations_are_found`,
  `test_ma_first_word_is_not_a_negation`; U5 `test_negation_gives_no_number`,
  `test_ma_as_first_word_is_answered`.
- *Identically named zones lose their ambiguity* (both, blocker/major): the vocabulary used distinct zone
  strings. Zones are now `ZoneRef(governorate, governorate_text, zone)` in the contract, the vocabulary and
  the selection; a shared name is `ambiguous` unless a named governorate narrows it to one. Tests: U3b
  `test_same_zone_name_two_governorates_kept_apart`, U5 `test_same_zone_name_two_governorates_is_ambiguous`,
  U4 `test_same_zone_name_in_two_governorates_stays_two_zones`.
- *Bad-lot isolation misses exceptions* (red team major, reproduced with `n=-1` in `lot_uniforms`): each
  lot's classification and simulation now run inside one per-lot guard; any exception is
  `simulation_error`. Test: U1 `test_lot_raising_inside_simulation_is_counted`, U4
  `test_raising_lot_counted_and_zone_still_forecast`.
- *Other inconsistent statuses remain forecastable* (audit major): `inconsistent` now covers any status whose
  implied step has no date or which is behind a dated later step (same reading as `derive_status`). Tests:
  U1 `test_approved_waiting_signature_without_board_date_is_inconsistent`,
  `test_status_behind_its_dates_is_inconsistent`.
- *Planned fixtures violate module boundaries* (audit major): insights tests no longer use
  `InMemoryRepository` or the location loading path; U4 and U5 take `lots=` and tests pass contract-built
  lots. The repository path stays in `app/tests` (U6), where the existing dashboard tests already use it.
- *The four-case assertion is wrong* (both): `durations.py:24-25` needs both dates of a transition, so
  removing a `board_date` made two steps thin. The fixture now removes a `commission_submission`, which
  leaves `board_date` at 4 and `signature_date` at 5, and the test asserts both counts. Both runs confirmed
  the main oracle (`[8, 28, 28]` for one lot, `[28, 28, 28]` for two).

**Raised and rejected**

- None.

**Could not be checked**

- Both runs: the new parser, routes and UI at runtime (not built); full suites, web builds, Docker and
  browser checks (their setup writes files or starts services). Both ran focused existing tests and
  `lint-imports`, passing, and found no same-wave file overlap and no unit over five files.
- The round 2 changes themselves were not re-audited by Codex (closed by ruling). The build's spec audit
  checks them against the named tests above.
