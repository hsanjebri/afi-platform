# Rassed: phase 2 charts on sample data and weekly brief

- **Issue:** #77
- **Status:** Draft (audit round 1 reconciled)
- **Kind / product:** features · rassed
- **Modules touched:** `platform/modules/insights`, `platform/modules/proc_rules` (one export),
  `platform/modules/proc_or` (an optional `as_of` on the schedule request), `platform/app`
  (worker, access, tests), `web/`, `scripts/docker/` (smoke)
- **Plan item:** R2-07 (phase 2, wave 3)
- **Base:** `origin/main` (written at `03bf735`, rebased onto `e432699` after audit round 1); branch
  `issue-77-phase2-charts-weekly-brief`
- **Date:** 2026-11-29

## Context

The Rassed dashboard (#74) shows five phase 1 views of the tender portfolio. R2-07 adds four views that need
data AFI has not provided (execution, payments, penalty rates, committee capacity), and a weekly note for the
Director General. The issue's scope is "committee load with a capacity line, penalty exposure with the 5% cap
marked, budget committed vs paid, zone progress map, and the Monday brief". Its `Done when` is "each chart is
marked as sample data and the brief is generated without manual steps".

The scope ruling posted on the issue binds this plan. The four charts go on the existing dashboard, and every
number comes from code: the rules, `proc_or`, and the penalty calculation with its cap. A chart built on the
labelled sample execution data (#57) carries the "sample data" label in French and Arabic. A scheduled worker job
builds the Monday brief on the Africa/Tunis clock. The job is safe to run twice, and the brief is stored and
readable from the dashboard and the API. The brief is never sent. Its words come from fixed fr/ar templates over
computed facts, and it reuses the Director General briefing facts in `proc_assistant` through its contract. The
charts and the brief follow the dashboard's permissions.

The repository is public. This plan describes data by its shape only.

## Current state

All paths are relative to the worktree root. Line numbers are from `03bf735`.

**The dashboard today**
- `platform/modules/insights/adapters/http.py:17-34` holds the only insights route, `GET /dashboard/rassed`. It
  calls `contract.rassed_dashboard(filters, include_risk=has_any_role(user, RISK_READERS))` (line 32), and a
  `ValueError` becomes a 422.
- `platform/modules/insights/contract.py:36`: `RISK_READERS = {procurement_officer, committee_secretariat,
  director_general}`. This equals `PLANNING` in `platform/app/access.py:20`.
- `platform/modules/insights/contract.py:21-28`: `HeadingKey` is a closed `Literal` of 19 keys.
  `Heading(key, params)` is at line 53. The words live in the web catalogues.
- `platform/modules/insights/contract.py:244-255`: `RassedDashboard` has the fields `as_of, risk_access,
  filters, options, summary, timeline, signed, durations, plan_gaps, watchlist, simulation`.
- `platform/modules/insights/dashboard.py:7-29`: `rassed_dashboard` calls `dashboard_context.load_context` once
  (line 9), then six builders.
- `platform/modules/insights/dashboard_context.py` imports only `proc_contracts.contract` and
  `proc_or.contract`. It exports the predicates `TIMELINE_STATUSES`, `is_dated` and `is_expired`, used at
  `dashboard_timeline.py:8`. `DashboardContext.settings` is an `ORSettings`
  (`dashboard_context.py`, the `settings: ORSettings = field(...)` line of the dataclass).
- `platform/modules/insights/store.py` (136 lines) is SQLAlchemy Core on schema `insights`, with the tables
  `events` and `daily_summary`. It wraps errors in `InsightsUnavailable` through the `_unavailable` context
  manager. `tunis_date` (line 78) computes the Tunis date in PostgreSQL. Idempotence today is an advisory lock
  plus delete and insert of the window.
- Migrations: `platform/modules/insights/migrations/insights_0001_schema.py` and `insights_0002_events.py`. The
  0002 docstring says later changes need a new `insights_000N`. `kernel/migrations/__init__.py:40-46` discovers
  owners by path, so there is no registry to edit.
- `platform/modules/insights/contract.py`: `capture_store(store)` is the existing pattern for swapping a store
  in tests.

**Data sources**
- Penalties: `platform/modules/proc_execution/contract.py` exposes `penalty_lines(as_of=None) ->
  list[PenaltyLine]` and `list_contracts()`.
  - `PenaltyLine` (line 61) carries `state`, `days_late`, `penalty` (capped), `uncapped`, `cap`, `capped`,
    `rule_id` and `label`.
  - `ExecutionContract` (line 40) carries `amount_excl_vat`, `start`, and `payments: list[Payment(paid_on,
    amount_excl_vat)]`, with `paid(as_of)` at line 56. `sample=True` and `label="simulé"` are on every model,
    and `SAMPLE_LABEL` is at line 15.
  - The penalty itself is `proc_rules.late_penalty`, with `PENALTY_CAP = Fraction(5, 100)` at
    `platform/modules/proc_rules/service.py:16`. That constant is **not** exported by
    `proc_rules/contract.py:11-24`. The cap boundary tests are at `proc_rules/tests/test_rules.py:123-145`.
- Sample file: `platform/modules/proc_execution/sample_contracts.yaml` holds six invented contracts. Each has a
  `start` date and dated payments, and one payment falls after today's date. It is loaded once per process
  (`proc_execution/service.py:98-100`). A contract has no zone field and no link to a tender lot.
- Committee: `platform/modules/proc_or/contract.py:478` is `schedule(ScheduleRequest) -> ScheduleResult`.
  - `ScheduleResult.session_load` is `list[SessionLoad(kind, date, capacity, used)]` (lines 215-219, 239-250),
    and `current_practice.session_load` is the first-come-first-served comparison.
  - Capacity is the Python default `ORSettings.commission_capacity = 5` (`proc_or/contract.py:47`). The service
    describes it as "hypothèse, à confirmer avec AFI". The session calendar is generated every 14 days from
    `as_of + 7` (`proc_or/service.py:49`). The solver limit is `solver_time_limit_s = 10.0` (line 51).
  - The route `POST /or/schedule` is `PLANNING` only (`platform/app/access.py:82`).
- Zones: `TenderLot.zone`, `governorate`, `directorate` and `location_status` are at
  `proc_contracts/contract.py:68-72`. They are free Arabic text, validated by a person or proposed by code
  (`proc_contracts/locations.py`).
- Penalty access: `GET /execution/penalties` and `GET /execution/exposure` are `READ_TENDERS | {legal_admin}`
  (`app/access.py:100-101`). Every dashboard reader can therefore already read penalty figures.

**Briefings**
- `platform/modules/proc_assistant/contract.py:147` is `gather_briefing_facts(as_of=None, *, settings=None) ->
  MorningBriefingFacts`. It returns `critical_total`, `worst: BriefingLot` (`lot_id`, `risk_display`,
  `expired`, `days_left`; "no amount, no bidder, no object", line 104), `risks_available` and
  `label="simulé"`.
  - The function builds only. It does not send anything and makes no model call.
  - `compose_morning_briefing` (line 154) is French only, with a 900-character spoken budget.
    `run_morning_briefing` (line 187) sends by Telegram.
- `proc_assistant` stores nothing (`SCHEMA = None`) and does not import `insights`. `insights` may import
  `proc_assistant.contract`, because the import-linter rule `modules.** -> modules.*.contract` at
  `platform/pyproject.toml:77-98` allows it.

**Worker**
- `platform/app/worker.py:22` sets `celery.conf.timezone = "Africa/Tunis"`.
- `platform/app/worker.py:23-28` holds `beat_schedule`, with four daily entries.
- `platform/app/worker.py:128-131` holds the `insights.nightly_summaries` task, which imports its contract lazily
  inside the function.
- `app/tests/test_watch_job.py:40` and `app/tests/test_insights_wiring.py` test beat entries through
  `schedule.hour` and `schedule.minute`.
- `app/tests/test_morning_briefing_job.py:71-76` iterates every beat entry.

**Access**
- `platform/app/access.py:110`: `("GET", "/dashboard/rassed"): READ_TENDERS`.
- `platform/app/tests/test_access.py:261` lists the same route, and line 290 asserts `len(LITERAL_MATRIX) ==
  len(POLICY) == 99 + 5 + 1 + 2`.

**Web**
- `web/app/[locale]/(rassed)/rassed/page.tsx` (70 lines) is an async server component.
  - Line 29 is `apiGet<RassedDashboardData>("/dashboard/rassed?...")`, and line 31 handles `ApiUnavailable`.
  - Lines 40-69 render the `.dash-grid` tiles, and lines 63-64 hold the last tile (`PlanGapChart`).
- Every chart is a server component drawing hand-written SVG. `web/components/rassed/signed-chart.tsx` is the
  pattern for cumulative lines.
  - Geometry comes from `web/lib/chart-scale.ts`, which holds `linearScale`, `niceMax` and `textAnchor`.
  - The text alternative is `DataTable`, in `web/components/rassed/data-table.tsx`.
- `web/lib/rassed-dashboard.ts` (323 lines) mirrors the contract by hand and holds `HEADING_KEYS`.
- `web/tests/dashboard-messages.test.ts` parses the Python `HeadingKey` from source.
  - `PARAMS` starts at line 18, and line 76 asserts `toHaveLength(19)`.
  - It requires all six Arabic plural branches for every numeric param.
- `web/tests/rassed-page.test.ts` reads `page.tsx` as text. It forbids `"use client"` in `components/rassed`
  and `Suspense`.
- `scripts/docker/smoke.sh:285-300` (`TITLES`, `rassed_texts`) and `scripts/docker/smoke_pages.py:190-193`
  (`NESTED`, `AT_LEAST`, `KNOWN`) check the dashboard HTML.
- `charts.simulated` reads "simulé" in French and "محاكاة" in Arabic.

**Found by audit round 1** (line numbers at `e432699`)
- `platform/modules/proc_rules/service.py:127`: `capped = raw > cap`. A penalty exactly equal to the cap is
  **not** capped.
- `platform/modules/proc_or/scheduler.py:90-97`: when the solver ends in a status other than `OPTIMAL` or
  `FEASIBLE`, it returns that status name with zero loads and no assignments. It does not raise.
- `platform/modules/proc_or/contract.py:194-196`: `ScheduleRequest` has no `as_of`.
  `proc_or/service.py:309-310` calls `build_context(req.settings)`. `build_context` (lines 68-80) already takes
  `as_of` and otherwise falls back to `get_settings().today()`.
- `platform/modules/proc_assistant/morning_briefing.py:247`: `uncomputed_total` counts lots whose risk could not
  be computed. When `critical_total == 0`, `worst is None` and `risks_available` is true, the facts do **not**
  mean that no lot is critical.
- `platform/modules/proc_execution/service.py:84`: the sample parser accepts a contract with a zero value.
- `platform/app/tests/test_api_rassed_dashboard.py:19`: `CONFIDENTIAL_KEYS = {"amount_tnd", "awardee",
  "object", "estimated_cost_kdt", "amount"}` is checked recursively on the dashboard body. The ruling keeps it
  unchanged.
- `.env.example:55` pins `AS_OF`.
- Tests that count the heading keys or the insights tables:
  - `platform/modules/insights/tests/test_contract.py:22-23` asserts exactly 19 heading keys.
  - `web/tests/rassed-dashboard.test.ts:92-94` asserts exactly 19 heading keys.
  - `platform/kernel/tests/test_migrations_all.py:54` lists the insights relations; lines 95-104 reject any
    relation that is not listed.
- `platform/modules/insights/tests/test_dashboard_context.py:435,457` replace `load_context` with
  `lambda filters, include_risk: ctx`.
- After the rebase, `platform/app/access.py:111` holds the dashboard route. `platform/app/tests/test_access.py:262`
  holds its matrix entry, and line 291 the count (`... + 1`). `scripts/docker/smoke.sh:291-306` holds `TITLES` and
  `rassed_texts`.

**Other consumers of the aggregate**
- `platform/app/tests/test_dg_synthesis_parity.py:12,109,124` calls `rassed_dashboard(DashboardFilters(),
  include_risk=True)`.
- `platform/modules/insights/tests/test_contract.py` and `test_dashboard_context.py` use the aggregate.

**What does not exist**
- No series, model, builder or heading key exists for committee load, penalty exposure, budget or zones in
  `insights`. `insights` does not import `proc_execution` or `proc_assistant`.
- No function returns a time series of committed or paid amounts.
- Recorded commission sessions do not exist. `TenderLot` has no session date, so committee load exists only as
  `proc_or`'s projection.
- The rules catalogue has no capacity value. The only value is the `proc_or` default, labelled an assumption.
- No geometry exists for Tunisian governorates or AFI zones anywhere in `web/` or `data/`, and `web/` has no map
  component or map library. The Dalila zone outlines are a different product's data behind
  `dalila_data.contract` and are not boundaries of Rassed's zones.
- No "données d'exemple" or "بيانات تجريبية" label exists in `web/messages/*.json`.
- No weekly or Monday brief exists anywhere: no model, no table, no route, no beat entry (`day_of_week` is unused)
  and no screen. `/rassed/briefing` is the Director General question screen, not a stored note.
- No Arabic briefing template exists. The `proc_assistant` composer is French only.
- The project has no freeze-time library. Time is injected through a parameter (`now`, `as_of`).
- No stubs: none of the functions above raises `NotImplementedError`.

## Approach

### Shape

1. **Four new series in the existing aggregate.** `RassedDashboard` gains four optional fields:
   `committee_load`, `penalty_exposure`, `budget` and `zones`. The one dashboard route keeps serving them, and
   the page still makes one dashboard call. Each series is built by a pure builder in `insights`, from inputs
   loaded through `proc_or.contract`, `proc_execution.contract` and `proc_rules.contract`.
2. **The weekly brief is a stored insights record.**
   - A new table `insights.weekly_brief` is keyed by the week's Monday.
   - The new task `insights.weekly_brief` runs every Monday at 07:30 Africa/Tunis. That is after the 07:00
     alert sync, and under `test_no_beat_entry_runs_briefing_before_alerts`.
   - The task builds the facts from the same series and from `proc_assistant.contract.gather_briefing_facts`,
     renders fixed fr/ar templates, and inserts once.
   - The new route `GET /dashboard/rassed/brief` reads it. The dashboard page shows it in a panel fed by a
     second call, so that a missing brief store never breaks the charts.
3. **Charts stay hand-written server SVG**, as in #74 (`docs/plans/2026-11-28-issue-74-dashboard-charts-watchlist.md`,
   "Recharts probe"). The series contract does not depend on that choice.

### Contract additions (fixed here so that Python and web build in parallel)

Everything below goes in `platform/modules/insights/contract.py`, with the names used verbatim.

```python
DataBasis = Literal["sample", "observed"]           # "sample": built on data AFI did not provide (labelled)

# HeadingKey gains 11 keys (total 30), in this order after the existing ones:
#  "committee.empty", "committee.full", "committee.withinCapacity",
#  "penalty.empty", "penalty.noneLate", "penalty.late",
#  "budget.empty", "budget.progress",
#  "zones.empty", "zones.late", "zones.noneLate"

SessionState = Literal["below", "full", "over"]

class CommitteeSession(BaseModel):
    date: date
    capacity: int
    used: int                       # proposed plan (proc_or optimisation)
    current_practice_used: int | None   # first come, first served; None when proc_or gave no comparison
    state: SessionState             # used < capacity: below; == : full; > : over

class CommitteeLoad(BaseModel):
    heading: Heading
    as_of: date
    sessions: list[CommitteeSession]    # kind == "commission" only, date ascending
    lots_waiting: int                   # assignments with needs_commission
    already_expired: int                # len(ScheduleResult.already_expired)
    solver_status: str
    capacity_source: Literal["assumption"] = "assumption"
    basis: DataBasis = "sample"
    label: Literal["simulé"] = "simulé"

PenaltyState = Literal["late_ongoing", "late_delivered"]

class PenaltyBar(BaseModel):
    # no amount of any kind per contract (ruling 1): shares of the contract value only
    ref: str
    state: PenaltyState
    days_late: int
    capped: bool                    # copied from the PenaltyLine (proc_rules: uncapped > cap, strictly)
    penalty_percent: Decimal        # line.penalty / contract value * 100, quantized 0.01 ROUND_HALF_UP
    uncapped_percent: Decimal       # line.uncapped / contract value * 100, same quantization
    rule_id: str

class PenaltyExposure(BaseModel):
    heading: Heading
    as_of: date
    cap_percent: Decimal            # PENALTY_CAP * 100 from proc_rules.contract, no literal 5 in insights
    bars: list[PenaltyBar]          # late, computable contracts; uncapped_percent desc, then ref
    contracts: int                  # every sample contract
    late: int                       # late contracts, computable or not
    capped_count: int               # bars with capped == True, exactly proc_rules' flag
    not_computable: int             # late contracts with a contract value <= 0: no share, no division
    rule_id: str = "late_penalty"
    kind: Literal["contractual"] = "contractual"
    basis: DataBasis = "sample"
    label: Literal["simulé"] = "simulé"

class BudgetPoint(BaseModel):
    month: str                      # YYYY-MM
    committed: Decimal              # cumulative, TND excl. VAT
    paid: Decimal                   # cumulative

class BudgetSeries(BaseModel):
    heading: Heading
    as_of: date
    points: list[BudgetPoint]       # January of as_of.year .. month of as_of; [] when empty
    committed_total: Decimal        # portfolio total over the counted contracts (no per-contract figure)
    paid_total: Decimal
    paid_percent: int | None        # floor(paid_total * 100 / committed_total); None when committed_total == 0
    contracts: int                  # contracts counted (start <= as_of and value > 0)
    not_computable: int             # contracts with a value <= 0, left out
    basis: DataBasis = "sample"
    label: Literal["simulé"] = "simulé"

DelayClass = Literal["no_activity", "on_track", "late", "critical"]

class ZoneTile(BaseModel):
    zone: str
    governorate: str | None
    lots: int                       # selected lots in this zone
    in_progress: int                # status in TIMELINE_STATUSES
    expired: int                    # in_progress and is_expired(lot, as_of)
    undated: int                    # in_progress and not is_dated(lot)
    signed: int                     # status == "signed"
    max_overrun_days: int           # max (as_of - j120).days over expired lots, 0 when none
    delay_class: DelayClass

class ZoneProgress(BaseModel):
    heading: Heading
    as_of: date
    tiles: list[ZoneTile]           # governorate (None last), then zone, by Python str order
    unset_zone_lots: int            # selected lots with no zone: counted, never placed
    critical_share: Literal["0.5"] = "0.5"   # internal recommendation, see rule 6
    basis: DataBasis = "observed"

# RassedDashboard gains, after `simulation`:
#   committee_load: CommitteeLoad | None = None     # None: restricted reader, proc_or raised, or the solver
#                                                   #   status is not OPTIMAL/FEASIBLE (never shown as zero load)
#   penalty_exposure: PenaltyExposure | None = None # None: proc_execution failed
#   budget: BudgetSeries | None = None              # None: proc_execution failed
#   zones: ZoneProgress | None = None               # None only if the builder raised

# ---- weekly brief ----
BRIEF_TZ = "Africa/Tunis"
COMMITTEE_TIME_LIMIT_S = 3.0
BriefSectionKey = Literal["portfolio", "risk", "committee", "penalties", "budget", "zones"]
BriefAudience = Literal["all", "risk_readers"]
BriefBasis = Literal["observed", "simulated", "sample"]

class BriefLine(BaseModel):
    key: str                        # a key of weekly_brief_text.LINES
    params: dict[str, int | str]
    text_fr: str
    text_ar: str

class BriefSection(BaseModel):
    key: BriefSectionKey
    audience: BriefAudience
    basis: BriefBasis
    status: Literal["computed", "unavailable"]
    title_fr: str
    title_ar: str
    lines: list[BriefLine]

class WeeklyBrief(BaseModel):
    week_start: date                # the Monday of the real Africa/Tunis date of the run, never AS_OF
    as_of: date                     # the facts' date: AS_OF when pinned, else the Tunis date; stated in the title
    generated_at: datetime          # aware, UTC
    template_version: int = 1
    title_fr: str
    title_ar: str
    footer_fr: str                  # "generated, not sent; figures computed by code"
    footer_ar: str
    sections: list[BriefSection]    # in BriefSectionKey order

class BriefResponse(BaseModel):
    status: Literal["available", "none"]
    risk_access: RiskAccess
    brief: WeeklyBrief | None       # sections already filtered for the reader

class WeeklyBriefRun(BaseModel):
    week_start: date
    as_of: date
    status: Literal["created", "exists"]

class BriefStore(Protocol):
    def get(self, week_start: date) -> WeeklyBrief | None: ...
    def latest(self) -> WeeklyBrief | None: ...
    def insert_if_absent(self, brief: WeeklyBrief) -> bool: ...   # True when this call inserted it

def generate_weekly_brief(now: datetime | None = None) -> WeeklyBriefRun: ...   # lazy: insights.weekly_brief_job
def read_weekly_brief(week_start: date | None, *, include_risk: bool) -> BriefResponse: ...
def brief_store(store: BriefStore) -> ContextManager[None]: ...     # test seam, like capture_store
def brief_week(now: datetime) -> date: ...
    # the Monday of the Africa/Tunis calendar date of `now` (aware, else ValueError); AS_OF plays no part
def facts_as_of(now: datetime, as_of_override: date | None) -> date: ...
    # as_of_override when set (AS_OF), else the Africa/Tunis date of `now`
```

Every public function imports its implementation lazily, as the existing functions do. Python serializes
`Decimal` as a JSON string, and the web parses it with `Number()` only for geometry, keeping the string for
display.

### Rules, each with the test that fails if it is broken

1. **Numbers from code.** Every number in a series or in the brief is computed by Python in `insights`, or copied
   from the contract that computed it: `proc_execution.penalty_lines`, `proc_or.schedule`,
   `proc_assistant.gather_briefing_facts` or `proc_rules.PENALTY_CAP`. No model is called anywhere in this
   change.
   - Test: `test_weekly_brief_text.py::test_templates_carry_no_digit`. No fr or ar template, title or footer
     contains a digit other than inside the literal "J120".
   - Test: `test_dashboard_penalty.py::test_cap_percent_comes_from_proc_rules`. It monkeypatches the exported
     constant and sees the change.
2. **The 5% cap is proc_rules', copied, never recomputed.** This follows ruling 4.
   - `PenaltyBar.capped` is copied from the `PenaltyLine`. `capped_count` counts that flag and nothing else.
   - The flag means "the computed penalty exceeded the cap and was brought back to it". At equality it is
     false. Every wording follows that meaning:
     - the heading `penalty.late {late, capped}` reads "dont {capped} au-delà du plafond";
     - the brief line `penalties.capped` reads "dépasse le plafond ... et y est ramenée";
     - the chart legend for `data-capped="true"` reads "Pénalité ramenée au plafond".
   - No wording says "at the cap" for a count.
   - The overflow drawn past the cap line is `uncapped_percent - cap_percent` when `capped`, and nothing
     otherwise.
   - Tests in `test_dashboard_penalty.py`:
     - `test_exactly_at_cap`: uncapped == cap gives `uncapped_percent == cap_percent == Decimal("5.00")`,
       `capped is False`, and `capped_count == 0`.
     - `test_one_millime_over_cap`: `capped` is true, `penalty_percent == cap_percent`, and `capped_count == 1`.
     - `test_one_millime_under_cap`: `capped is False` and `capped_count == 0`.
     - `test_end_to_end_with_proc_rules`: real `late_penalty` lines at days_late chosen to land just below,
       exactly on, and just above the cap. The counts are 0, 0 and 1.
   - Test in `test_weekly_brief.py`: `test_capped_line_counts_strictly_above_cap`. With one contract exactly at
     the cap and one above it, the line says 1.
   - W4 tests: `test_no_overflow_exactly_at_cap` and `test_overflow_just_above_cap`.
3. **The capacity line.** A session's `state` is `below` when `used < capacity`, `full` when `used ==
   capacity`, and `over` when `used > capacity`. The heading is `committee.full` with params `{full, sessions}`
   when at least one session is `full` or `over`, `committee.withinCapacity` with `{sessions}` otherwise, and
   `committee.empty` when there is no commission session.
   - Tests in `test_dashboard_committee.py`:
     - `test_used_equal_capacity_is_full`.
     - `test_used_one_below_is_below`.
     - `test_used_above_is_over`. This one is defensive, since an optimal plan never exceeds capacity.
     - `test_capacity_varies_per_session`. Custom sessions draw a step line, so capacity is per session and
       never a single series constant.
4. **Who sees what (dashboard permissions).**
   - The route policies stay `READ_TENDERS`.
   - `committee_load` is built only when `include_risk` is true, and `None` otherwise. It comes from
     `proc_or.schedule`, whose route is `PLANNING`, and `PLANNING == RISK_READERS`.
   - `penalty_exposure`, `budget` and `zones` are served to every dashboard reader. Every `READ_TENDERS` role
     already reads penalties and exposure (`access.py:100-101`), and the zone counts come from the lot
     statuses the timeline already shows them.
   - In the brief, the `risk` and `committee` sections have audience `risk_readers` and are removed from the
     response for a reader without `RISK_READERS`.
   - Tests in `app/tests/test_api_rassed_dashboard.py`:
     - `test_restricted_reader_gets_no_committee_load`, which also asserts that `proc_or.schedule` was not
       called.
     - `test_restricted_reader_gets_penalties_and_budget`.
     - The existing confidentiality assertion (`CONFIDENTIAL_KEYS`, line 19) stays **unchanged** and must keep
       passing on a body that now carries the four series. No series has an `amount` key (ruling 1).
   - Tests in `app/tests/test_api_weekly_brief.py`:
     - `test_restricted_reader_sees_no_risk_or_committee_section`: no `risk_display` value and no section key
       `risk` or `committee` in the body.
     - `test_planning_reader_sees_all_sections`.
5. **Failure is never a reassuring value** (ruling 2). Failure isolation follows from it.
   - A failure of `proc_or.schedule`, `proc_execution` or `gather_briefing_facts`, or of a builder, leaves that
     series `None`, or that brief section `status="unavailable"` with its `*.unavailable` line. It leaves every
     other series and the phase 1 dashboard unchanged. Only the exception class name is logged.
   - **A schedule whose `solver_status` is not `OPTIMAL` or `FEASIBLE` is unavailable.** `load_schedule`
     returns `None` for it, so the chart shows "unavailable" and the brief shows `committee.unavailable`. The
     solver's zero loads are never drawn or counted.
   - **Risks that cannot be computed are unknown.**
     - When `facts.uncomputed_total > 0`, the brief writes `risk.criticalAmongComputed {count}` and
       `risk.uncomputed {count}`. It never writes `risk.none` or a bare `risk.critical`.
     - `risk.none` is written only when `critical_total == 0`, `uncomputed_total == 0` and `risks_available`.
   - **A contract with a value of 0 or less is not computable.** It is left out of the penalty shares and the
     budget totals and counted in `not_computable`. No division by it ever happens, and the builders guard the
     division themselves rather than relying on the loader's catch.
   - Tests:
     - `test_dashboard_phase2_wiring.py::test_execution_failure_leaves_other_series`.
     - `test_dashboard_phase2_wiring.py::test_schedule_failure_leaves_other_series`.
     - `test_dashboard_phase2_wiring.py::test_unsolved_schedule_is_unavailable`: status `UNKNOWN` with zero
       loads gives `committee_load is None`.
     - `test_dashboard_phase2_wiring.py::test_builder_failure_leaves_other_series`.
     - `test_dashboard_penalty.py::test_zero_value_contract_not_computable`: a late contract with value 0 adds
       no bar, makes `not_computable == 1`, and raises nothing.
     - `test_dashboard_budget.py::test_zero_value_contract_not_computable`.
     - `test_dashboard_budget.py::test_paid_percent_none_when_nothing_committed`.
     - `test_weekly_brief.py::test_facts_failure_marks_risk_section_unavailable`.
     - `test_weekly_brief.py::test_uncomputed_risks_never_say_none`: `uncomputed_total=1`, `critical_total=0`,
       `worst=None`. The section has no `risk.none` line and has `risk.uncomputed`.
     - `test_weekly_brief.py::test_unsolved_committee_section_unavailable`.
6. **Zone delay class.**
   - `no_activity` when `in_progress == 0`.
   - `on_track` when `expired == 0`.
   - `late` when `expired * 2 < in_progress`.
   - `critical` otherwise, which means an expired share of at least one half.
   - The threshold is an internal recommendation, shown as such on screen.
   - Tests in `test_dashboard_zones.py`:
     - `test_exactly_half_expired_is_critical` (2 of 4).
     - `test_one_of_three_is_late`.
     - `test_no_in_progress_is_no_activity`.
     - `test_lot_without_zone_is_counted_not_placed`.
     - `test_zone_filter_keeps_one_tile`.
7. **Budget.**
   - A contract is committed in the month of `start` when `start <= as_of` and its value is greater than 0. A
     contract with `start` after `as_of`, with no `start`, or with a value of 0 or less is left out, and so are
     its payments.
   - The series carries portfolio totals only, under the keys `committed` and `paid`, never per-contract
     figures (ruling 1).
   - A payment counts in the month of `paid_on` when `paid_on <= as_of`.
   - Amounts before January of `as_of.year` are carried into the first point.
   - Tests in `test_dashboard_budget.py`:
     - `test_last_point_equals_proc_execution_paid`: the final `paid` equals `sum(c.paid(as_of))` over the
       counted contracts.
     - `test_payment_on_as_of_counts_next_day_does_not`.
     - `test_paid_never_exceeds_committed_in_sample`.
     - `test_empty_contracts_gives_budget_empty`.
     - `test_carry_before_january`.
8. **The week follows the real Tunis clock** (ruling 3). `brief_week(now)` takes the Africa/Tunis calendar
   date of `now`, through `zoneinfo` as `proc_legal/service.py:7,101` already does, and returns the Monday of
   that date.
   - A naive `now` raises `ValueError`.
   - A pinned `AS_OF` (`settings.as_of`, set in `.env.example:55`) **never** changes the week. It only sets
     `facts_as_of`, the date the facts are computed for. The brief states that date in its title ("faits arrêtés
     au {asOf}").
   - Tests in `test_weekly_brief.py`:
     - `test_pinned_as_of_does_not_freeze_week`: two runs on consecutive Mondays with `AS_OF` pinned give two
       stored briefs, with `week_start` one week apart and the same `as_of`.
     - `test_title_states_as_of`.
     - `test_monday_tunis_midnight`: `2026-11-29T23:00:00+00:00` is Monday 00:00 in Tunis, so the week starts
       2026-11-30.
     - `test_one_second_before_tunis_midnight`: `2026-11-29T22:59:59+00:00` gives a week starting 2026-11-23.
     - `test_sunday_evening_utc_plus_one_offset`.
     - `test_naive_now_refused`.
9. **Safe to run twice.**
   - `generate_weekly_brief` first calls `store.get(week_start)` and returns `exists` without computing if the
     row is there.
   - Otherwise it computes and calls `insert_if_absent`, an `INSERT ... ON CONFLICT (week_start) DO NOTHING
     RETURNING week_start`. The memory store uses a lock with the same semantics.
   - The stored brief is never updated by a second run.
   - Tests:
     - `test_weekly_brief.py::test_second_run_returns_exists_and_keeps_first`.
     - `test_weekly_brief.py::test_concurrent_insert_one_wins`, using the memory store with two inserts.
     - `test_brief_store_sql.py::test_insert_twice_keeps_one_row` (integration).
10. **Generated, never sent.** The brief task stores and returns only. It calls no notifier, `send_briefing` or
    `run_morning_briefing`.
    - Test, through real generation: `test_weekly_brief.py::test_generation_sends_nothing` (U7b). It runs the
      real `generate`, with only the data contracts faked, while these are monkeypatched to raise:
      `proc_contracts.contract.send_briefing`, `proc_contracts.contract.notify_alerts`,
      `proc_assistant.contract.run_morning_briefing` and `proc_assistant.contract.speak_morning_briefing`. The
      brief is still created.
    - Test, through the worker: `app/tests/test_weekly_brief_job.py::test_job_end_to_end_sends_nothing` (U10).
      `worker.weekly_brief.run()` is run on the real generator under the same raising monkeypatches.
11. **No confidential or free text in the brief.**
    - Brief params are integers, dates, the two portfolio budget totals, `lot_id`, `risk_display` and the zone
      counts. There is no per-contract amount.
    - No tender object, bidder name, offer amount, estimate, or zone name.
    - Test: `test_weekly_brief.py::test_brief_carries_no_object_or_bidder`. It plants marker strings in a lot's
      `object` and bidder fields and checks they are absent from the brief JSON.
12. **Sample labels.**
    - Every series with `basis == "sample"` renders the badge `charts.basis.sample`, which reads "Données
      d'exemple" / "بيانات تجريبية".
    - The zones series (`basis == "observed"`) renders `charts.basis.observed`, which reads "Données du suivi
      AFI" / "بيانات متابعة الوكالة".
    - Every brief section with basis `sample` carries "(données d'exemple)" / "(بيانات تجريبية)" in its title.
    - Tests:
      - The component tests `test_*_has_sample_badge_fr_and_ar`.
      - `test_weekly_brief_text.py::test_sample_sections_titled_sample`.

### Builders and loaders

These are the new `insights` files.

- **`dashboard_execution.py`**
  - `build_penalty_exposure(contracts, lines, as_of, cap: Fraction) -> PenaltyExposure`.
  - `build_budget(contracts, as_of) -> BudgetSeries`.
  - Both are pure. Each guards its own division: a contract with a value of 0 or less is counted in
    `not_computable` before any division (rule 5).
  - The contract value is read from `ExecutionContract.amount_excl_vat`, joined by `ref`. It is used only
    inside the builder and never serialized (ruling 1).
  - The penalty headings:
    - `penalty.empty {}` when there are no contracts.
    - `penalty.noneLate {contracts}` when `late == 0`.
    - `penalty.late {late, capped}` otherwise, with `capped = capped_count`.
  - The budget headings:
    - `budget.empty {}` when `committed_total == 0`.
    - `budget.progress {paidPercent}` otherwise.
- **`dashboard_committee.py`**
  - `build_committee_load(result: ScheduleResult, as_of) -> CommitteeLoad`, which is pure.
  - `current_practice_used` is matched by `(kind, date)` from `result.current_practice.session_load`.
- **`dashboard_zones.py`**
  - `build_zone_progress(ctx: DashboardContext) -> ZoneProgress`, which is pure. It reads `ctx.lots`, which is
    already filtered.
  - Headings:
    - `zones.empty {}` when there are no tiles.
    - `zones.late {late, zones}` when at least one tile is `late` or `critical`.
    - `zones.noneLate {zones}` otherwise.
- **`dashboard_sources.py`**
  - `load_execution(as_of) -> tuple[list[ExecutionContract], list[PenaltyLine]] | None` reads
    `proc_execution.contract`.
  - `load_schedule(settings: ORSettings, as_of: date) -> ScheduleResult | None` calls
    `proc_or.contract.schedule(ScheduleRequest(settings=settings.model_copy(update={"solver_time_limit_s":
    min(settings.solver_time_limit_s, COMMITTEE_TIME_LIMIT_S)}), as_of=as_of))`. The `as_of` field is added
    by U1b, so the schedule is computed for the same date as the rest of the dashboard and the brief.
  - `load_schedule` returns `None` when `result.solver_status not in {"OPTIMAL", "FEASIBLE"}` (rule 5).
  - Each loader catches `Exception`, logs the class name, and returns `None`.
  - `dashboard.py` also wraps each new builder call so that a builder exception leaves only that series
    `None`.
- **`dashboard.py`**
  - It adds `build(filters, include_risk, as_of=None) -> RassedDashboard`, which the contract function calls
    with `as_of=None`. The brief job passes its `as_of`.
  - It wires the four series, calling `load_schedule(ctx.settings, ctx.as_of)` only when `include_risk`.
- **`brief_store.py`**
  - `MemoryBriefStore`.
  - `SqlBriefStore`, which delegates to new functions in `store.py`.
  - `current_store()` and the `override(store)` context manager.
- **`weekly_brief_text.py`**
  - `TITLES`, `LINES`, `BRIEF_TITLE`, `FOOTER`: dictionaries of `(fr, ar)` templates with `{name}`
    placeholders.
  - `render(key, params) -> (fr, ar)`.
  - `fmt_amount(Decimal) -> str`: whole dinars, ROUND_HALF_UP, groups of three separated by U+202F. It is used
    only for the two portfolio budget totals.
  - `fmt_date(date) -> str`: `dd/mm/yyyy`.
  - Numbers are formatted only here.
- **`weekly_brief.py`**
  - `compose(dashboard: RassedDashboard, facts: MorningBriefingFacts | None, as_of, week_start, now) ->
    WeeklyBrief`, which is pure.
  - `brief_week(now) -> date` and `facts_as_of(now, as_of_override) -> date`, per rule 8.
  - `filter_for(brief, include_risk) -> WeeklyBrief`.
- **`weekly_brief_job.py`**
  - `generate(now=None) -> WeeklyBriefRun`.
  - `read(week_start, include_risk) -> BriefResponse`.

### Brief templates (fixed; the implementer copies them verbatim)

Section titles:

| key | audience | basis | fr | ar |
| --- | --- | --- | --- | --- |
| portfolio | all | observed | Portefeuille | المحفظة |
| risk | risk_readers | simulated | Risque J120 (simulé) | خطر J120 (محاكاة) |
| committee | risk_readers | sample | Charge des commissions (données d'exemple) | عبء اللجان (بيانات تجريبية) |
| penalties | all | sample | Pénalités de retard (données d'exemple) | غرامات التأخير (بيانات تجريبية) |
| budget | all | sample | Budget engagé et payé (données d'exemple) | الميزانية الملتزم بها والمدفوعة (بيانات تجريبية) |
| zones | all | observed | Avancement par zone | التقدم حسب المنطقة |

Brief title: fr `Note hebdomadaire du {weekStart}, faits arrêtés au {asOf}`, ar
`المذكرة الأسبوعية ليوم {weekStart}، الوقائع محسوبة إلى غاية {asOf}`.

Footer: fr `Note générée automatiquement et non envoyée. Chiffres calculés par le code.`, ar
`مذكرة مولدة آليا وغير مرسلة. الأرقام محسوبة بالبرمجة.`

Lines. Each template is "label: value", so it needs no plural grammar.

| key | params | fr | ar |
| --- | --- | --- | --- |
| portfolio.inProgress | count | Lots en cours : {count} | الأقساط الجارية: {count} |
| portfolio.underEvaluation | count | En évaluation : {count} | قيد التقييم: {count} |
| portfolio.alerts | count, urgent | Alertes ouvertes : {count}, dont urgentes : {urgent} | التنبيهات المفتوحة: {count}، منها العاجلة: {urgent} |
| portfolio.j120Expired | count | J120 dépassé sans signature : {count} | J120 منقضٍ دون إمضاء: {count} |
| risk.critical | count | Lots à risque critique : {count} | أقساط ذات خطر حرج: {count} |
| risk.criticalAmongComputed | count | Lots à risque critique parmi les risques calculés : {count} | أقساط ذات خطر حرج من بين المخاطر المحتسبة: {count} |
| risk.uncomputed | count | Lots dont le risque n'a pas pu être calculé (inconnu) : {count} | أقساط تعذّر احتساب خطرها (غير معروف): {count} |
| risk.worst | lot, risk, daysLeft | Lot le plus exposé : {lot}, risque {risk}, jours restants avant J120 : {daysLeft} | القسط الأكثر عرضة: {lot}، الخطر {risk}، الأيام المتبقية قبل J120: {daysLeft} |
| risk.worstExpired | lot | Lot le plus exposé : {lot}, J120 déjà dépassé | القسط الأكثر عرضة: {lot}، تجاوز J120 |
| risk.none | | Aucun lot à risque critique | لا يوجد قسط ذو خطر حرج |
| risk.unavailable | | Risque non calculé cette semaine | لم يُحتسب الخطر هذا الأسبوع |
| committee.next | date, used, capacity | Prochaine séance : {date}, dossiers : {used} pour une capacité de {capacity} | الجلسة القادمة: {date}، الملفات: {used} من طاقة {capacity} |
| committee.full | full, sessions | Séances à pleine capacité : {full} sur {sessions} | الجلسات بكامل طاقتها: {full} من {sessions} |
| committee.none | | Aucune séance dans l'horizon | لا جلسة في الأفق |
| committee.unavailable | | Charge non calculée cette semaine | لم يُحتسب العبء هذا الأسبوع |
| penalties.late | late, contracts | Marchés en retard : {late} sur {contracts} | الصفقات المتأخرة: {late} من {contracts} |
| penalties.capped | count, cap | Marchés dont la pénalité dépasse le plafond de {cap} % et y est ramenée : {count} | صفقات تجاوزت غرامتها سقف {cap}٪ فأُرجعت إليه: {count} |
| penalties.notComputable | count | Marchés en retard sans valeur exploitable (non calculables) : {count} | صفقات متأخرة دون قيمة قابلة للاحتساب: {count} |
| penalties.unavailable | | Pénalités non calculées cette semaine | لم تُحتسب الغرامات هذا الأسبوع |
| budget.committed | total | Total engagé du portefeuille : {total} TND HT | مجموع الالتزامات في المحفظة: {total} دينار دون اعتبار الأداءات |
| budget.paid | total, percent | Total payé du portefeuille : {total} TND HT, soit {percent} % de l'engagé | مجموع المدفوعات في المحفظة: {total} دينار دون اعتبار الأداءات، أي {percent}٪ من الملتزم به |
| budget.empty | | Aucun marché engagé | لا توجد صفقة ملتزم بها |
| budget.unavailable | | Budget non calculé cette semaine | لم تُحتسب الميزانية هذا الأسبوع |
| zones.late | late, zones | Zones en retard : {late} sur {zones} | المناطق المتأخرة: {late} من {zones} |
| zones.critical | count | Zones critiques : {count} | المناطق الحرجة: {count} |
| zones.none | | Aucun lot localisé | لا يوجد قسط محدد الموقع |

`lot` is `BriefingLot.lot_id`, not `lot_label`, which is French. `risk` is `BriefingLot.risk_display` as
`proc_or` formats it. `cap` is `cap_percent` with the trailing zeros stripped.

Section composition, from the dashboard built with `include_risk=True` and filters left empty:
- **portfolio**: `summary.in_progress`, `summary.under_evaluation`, `summary.alerts` and `summary.urgent`,
  `summary.j120_expired`.
- **risk** (rule 5):
  - `facts is None` or `not facts.risks_available` gives `unavailable`, with the line `risk.unavailable`.
  - Otherwise, when `uncomputed_total > 0`: `risk.criticalAmongComputed {critical_total}`, then
    `risk.uncomputed {uncomputed_total}`, then `risk.worst` or `risk.worstExpired` when `worst` is set.
  - Otherwise, when `critical_total == 0` and `worst is None`: `risk.none` alone.
  - Otherwise: `risk.critical {critical_total}`, then `risk.worst` or `risk.worstExpired` when `worst` is set.
- **committee**:
  - `committee.next` for the first session.
  - `committee.full` when it applies, and `committee.none` when there is no session.
  - `committee_load is None` gives `unavailable`. That covers a raised error and an unsolved schedule.
- **penalties**: `late`, then `capped` when `capped_count > 0`, then `notComputable` when `not_computable > 0`.
  There is no penalty total, because one late contract would expose its own amount (ruling 1).
- **budget**: `committed` and `paid` (portfolio totals), or `budget.empty` when `committed_total == 0`.
- **zones**: `zones.late` with `late` = the number of tiles of class late or critical, plus `zones.critical`
  when at least one tile is critical, or `zones.none`.

### Rejected

- **A real geographic map.** No boundary geometry for AFI's zones or governorates exists in the repository, and
  none has a known licence. The zone map is therefore a schematic tile map:
  - one tile per zone, grouped in rows by governorate, coloured by `delay_class`;
  - a legend and a data table.

  It is labelled "Carte schématique" / "خريطة تخطيطية". A geographic base map is a follow-up (see Out of scope).
- **`proc_drafts.dg_synthesis` for the brief.** It creates a stored draft, which is a person's document, on
  every call (`proc_drafts/contract.py:204`), and it is guarded by `DRAFT_EDITORS`. A weekly job must not create
  drafts.
- **`compose_morning_briefing`.** It is French only, has a spoken 900-character budget, and has no Arabic.
  `gather_briefing_facts` is the reusable part of the Director General briefing and is used. `run_morning_briefing`
  sends, so it is excluded by rule 10.
- **Embedding the brief in `RassedDashboard`.** That would make the dashboard depend on the database. A second
  call isolates it.
- **Recomputing a capped flag or a cap in `insights`.** That would make a second source of truth for the cap
  (rule 2).

## Work units

All Python paths are under `platform/`, and the `insights` module is `platform/modules/insights/` (written
`insights/` below). Run commands from `platform/` for Python and from `web/` for web. No unit installs anything.

### U1: export the penalty cap from proc_rules

- **Module:** `platform/modules/proc_rules`
- **Depends on:** none
- **Files:**
  - `modules/proc_rules/contract.py`: the import block at lines 11-14 and `__all__` at lines 18-23.
  - `modules/proc_rules/tests/test_contract_exports.py` (new).
- **Change:** add `PENALTY_CAP` to the `from modules.proc_rules.service import (...)` block and to `__all__`.
  Nothing else.
- **Tests:** `test_contract_exports.py::test_penalty_cap_exported` asserts
  `contract.PENALTY_CAP == Fraction(5, 100)` and that it is the same object as the service constant.
- **Done when:** `pytest modules/proc_rules -rs` is green and `lint-imports` passes.

### U1b: an optional date on the schedule request

- **Module:** `platform/modules/proc_or`
- **Depends on:** none
- **Files:**
  - `modules/proc_or/contract.py`: `ScheduleRequest`, lines 194-196.
  - `modules/proc_or/service.py`: `schedule`, lines 309-310.
  - `modules/proc_or/tests/test_schedule_as_of.py` (new).
- **Change:**
  - Add `as_of: date | None = None  # None = settings' today, as before` to `ScheduleRequest`.
  - In `service.schedule`, call `build_context(req.settings, as_of=req.as_of)` when no `ctx` is given.
  - Behaviour without `as_of` is unchanged.
- **Tests:** `test_schedule_as_of.py`:
  - `test_sessions_start_from_request_as_of`: the first commission session is `as_of + 7` days for an
    explicit `as_of` that differs from `get_settings().today()`.
  - `test_default_unchanged`: without `as_of`, the sessions match today's behaviour.
- **Done when:** `pytest modules/proc_or -rs` is green.

### U2: insights contract additions

- **Module:** `insights`
- **Depends on:** none
- **Files:**
  - `insights/contract.py`: `HeadingKey` at lines 21-28, models appended after `Watchlist`/`SimulationSnapshot`
    (around line 235), `RassedDashboard` at lines 244-255, and the new functions appended before `health()`
    (around line 381).
  - `insights/tests/test_contract_phase2.py` (new).
  - `insights/tests/test_contract.py`: lines 22-23. The count of 19 becomes 30.
- **Change:**
  - Add every name in "Contract additions" verbatim: `DataBasis`, the 11 heading keys in the given order, all
    the models, `BRIEF_TZ`, `COMMITTEE_TIME_LIMIT_S`, `BriefStore` (a `typing.Protocol`), and the four
    functions, each a thin lazy import.
    - `generate_weekly_brief` delegates to `insights.weekly_brief_job.generate`.
    - `read_weekly_brief` delegates to `weekly_brief_job.read`.
    - `brief_store` delegates to `brief_store.override`.
    - `brief_week` and `facts_as_of` delegate to `weekly_brief`.
  - Add the four `RassedDashboard` fields as optional with default `None`, so that the existing builders and
    tests stay green.
- **Tests:** `test_contract_phase2.py`:
  - `test_heading_keys_extended`: 30 keys, the 19 old ones first in their old order.
  - `test_dashboard_new_fields_default_none`.
  - `test_session_state_literal`.
  - `test_brief_response_none_shape`.
  - `test_decimal_serializes_as_string`.
- **Done when:** `pytest modules/insights -rs` and `lint-imports` are green.

### U3: penalty and budget builders

- **Module:** `insights`
- **Depends on:** U2
- **Files:**
  - `insights/dashboard_execution.py` (new).
  - `insights/tests/test_dashboard_penalty.py` (new).
  - `insights/tests/test_dashboard_budget.py` (new).
- **Change:** implement `build_penalty_exposure` and `build_budget` per rules 2 and 7 and the headings above.
  - Late contracts are the lines with `state in {"late_ongoing", "late_delivered"}` and `days_late > 0`. They
    are joined to the contracts by `ref` for the contract value, which stays internal.
  - A late contract with a value of 0 or less becomes `not_computable`, not a bar.
  - `cap_percent = Decimal(cap.numerator * 100) / Decimal(cap.denominator)`.
  - Construct `ExecutionContract` and `PenaltyLine` from `proc_execution.contract` in the tests. Do not read the
    YAML.
- **Tests:**
  - All the tests named under rules 2 and 7.
  - `test_cap_percent_comes_from_proc_rules`: the builder is given `Fraction(1, 10)` and returns `10`.
  - `test_end_to_end_with_proc_rules`: uses the existing `proc_rules.contract.late_penalty` to build the
    lines, and passes `Fraction(5, 100)` as `cap`. Importing `PENALTY_CAP` is U5's job, so U3 does not wait
    for U1.
  - `test_bars_sorted_and_filtered`.
  - `test_headings`, covering every key.
  - `test_no_amount_key_serialized`: the JSON of both series has no key containing `amount`.
- **Done when:** `pytest modules/insights/tests/test_dashboard_penalty.py
  modules/insights/tests/test_dashboard_budget.py -rs` is green.

### U4: committee and zone builders

- **Module:** `insights`
- **Depends on:** U2
- **Files:**
  - `insights/dashboard_committee.py` (new).
  - `insights/dashboard_zones.py` (new).
  - `insights/tests/test_dashboard_committee.py` (new).
  - `insights/tests/test_dashboard_zones.py` (new).
- **Change:** implement `build_committee_load` per rule 3 and `build_zone_progress` per rule 6.
  - Use `dashboard_context.TIMELINE_STATUSES`, `is_dated` and `is_expired`. Never redefine expiry.
  - Build the zone fixtures with `tests/dashboard_helpers.py` (`lot(..., zone=...)`, `context(...)`), which is
    read only.
  - Build `ScheduleResult` and `SessionLoad` directly from `proc_or.contract` in the tests.
- **Tests:**
  - Every test named under rules 3 and 6.
  - `test_only_commission_sessions_sorted`.
  - `test_current_practice_matched_by_date`.
  - `test_zone_order_governorate_none_last`.
  - `test_max_overrun_days`.
  - `test_headings`.
- **Done when:** both test files are green.

### U5: wire the four series into the aggregate

- **Module:** `insights`
- **Depends on:** U1, U1b, U2, U3, U4
- **Files:**
  - `insights/dashboard.py`: the whole of it, lines 1-29.
  - `insights/dashboard_sources.py` (new).
  - `insights/tests/test_dashboard_phase2_wiring.py` (new).
  - `insights/tests/test_dashboard_context.py`: lines 435 and 457. The two `load_context` doubles become
    `lambda filters, include_risk, as_of=None: ctx`.
- **Change:**
  - Implement `dashboard_sources.py` as described in "Builders and loaders".
  - In `dashboard.py`, add `build(filters, include_risk, as_of=None)`. It passes `as_of` to
    `load_context(filters, include_risk=include_risk, as_of=as_of)`, whose `as_of` parameter already exists.
  - Keep `rassed_dashboard(filters, include_risk)` as `build(filters, include_risk)`.
  - Fill `committee_load` only when `include_risk`, from `load_schedule(ctx.settings, ctx.as_of)`.
  - Fill `penalty_exposure` and `budget` from `load_execution(ctx.as_of)`, with
    `rules_contract.PENALTY_CAP`.
  - Fill `zones` from `build_zone_progress(ctx)`.
- **Tests:** `test_dashboard_phase2_wiring.py`, using monkeypatches of `dashboard_sources`'s contract calls and
  `load_context`:
  - `test_full_reader_gets_four_series`.
  - `test_restricted_does_not_call_schedule`.
  - `test_schedule_failure_leaves_other_series`.
  - `test_execution_failure_leaves_other_series`.
  - `test_schedule_time_limit_bounded`: the settings passed carry `solver_time_limit_s <= 3.0`.
  - `test_as_of_passed_through`: the `ScheduleRequest` carries `as_of == ctx.as_of`, and
    `penalty_lines` receives the same date.
  - `test_unsolved_schedule_is_unavailable`.
  - `test_builder_failure_leaves_other_series`.
- **Done when:** `pytest modules/insights -rs` is green, including the existing dashboard tests and
  `app/tests/test_dg_synthesis_parity.py`.

### U6: brief store and migration

- **Module:** `insights`
- **Depends on:** U2
- **Files:**
  - `insights/store.py`: add a `weekly_brief` `Table` and three functions after `tunis_date` (line 78).
  - `insights/migrations/insights_0003_weekly_brief.py` (new).
  - `insights/brief_store.py` (new).
  - `insights/tests/test_brief_store.py` (new).
  - `insights/tests/test_brief_store_sql.py` (new, integration).
  - `platform/kernel/tests/test_migrations_all.py`: line 54. Add `"weekly_brief"` to the insights relation set.
- **Change:**
  - Table `insights.weekly_brief` has the columns:
    - `week_start date PRIMARY KEY`
    - `as_of date NOT NULL`
    - `generated_at timestamptz NOT NULL`
    - `template_version int NOT NULL`
    - `payload jsonb NOT NULL`, holding `WeeklyBrief.model_dump(mode="json")`.
  - Add a check constraint `extract(isodow from week_start) = 1`.
  - The migration is a frozen copy of these definitions, with revision `insights_0003` and down revision
    `insights_0002`. Downgrade drops the table.
  - The store functions:
    - `get_brief(engine, week_start)`.
    - `latest_brief(engine)`, ordered by `week_start DESC LIMIT 1`.
    - `insert_brief_if_absent(engine, payload) -> bool`, using `ON CONFLICT DO NOTHING RETURNING`.
    - Each is wrapped in `_unavailable`.
  - In `brief_store.py`:
    - `MemoryBriefStore` uses a `threading.Lock`.
    - `SqlBriefStore` validates the payload back into `WeeklyBrief`.
    - `current_store()` returns the override, if one is set, else `SqlBriefStore(get_engine())`.
    - `override(store)` is a context manager.
- **Tests:**
  - `test_brief_store.py`, covering the memory store:
    - `test_insert_if_absent_once`.
    - `test_latest_is_max_week`.
    - `test_get_missing_none`.
    - `test_override_restores`.
  - `test_brief_store_sql.py`, marked `integration` with the `skipif(not db_available())` pattern of
    `insights/tests/test_store_sql.py`:
    - `test_insert_twice_keeps_one_row`.
    - `test_non_monday_rejected_by_check`.
    - `test_roundtrip_payload`.
    - `test_upgrade_downgrade`.
- **Done when:** `pytest modules/insights/tests/test_brief_store.py -rs` is green locally, and the integration
  file is green with PostgreSQL (CI starts it).

### U7a: brief templates and composer

- **Module:** `insights`
- **Depends on:** U2
- **Files:**
  - `insights/weekly_brief_text.py` (new).
  - `insights/weekly_brief.py` (new).
  - `insights/tests/test_weekly_brief_text.py` (new).
  - `insights/tests/test_weekly_brief.py` (new). This unit writes the compose, week and filter tests, and U7b
    appends to the file.
- **Change:**
  - Copy the templates from "Brief templates" verbatim.
  - Implement:
    - `render`, `fmt_amount` and `fmt_date`.
    - `brief_week(now)` and `facts_as_of(now, as_of_override)` per rule 8, using `zoneinfo.ZoneInfo(BRIEF_TZ)`.
    - `compose(...)` per "Section composition".
    - `filter_for(brief, include_risk)`, which drops sections whose audience is `risk_readers` when
      `include_risk` is false.
- **Tests:**
  - `test_weekly_brief_text.py`:
    - `test_every_line_has_fr_and_ar`.
    - `test_placeholders_match_params`.
    - `test_templates_carry_no_digit`.
    - `test_render_leaves_no_brace`.
    - `test_sample_sections_titled_sample`.
    - `test_fmt_amount_rounding_and_grouping`, with 0, 999, 1000, and .5 rounding up.
  - `test_weekly_brief.py`:
    - The week tests of rule 8, except `test_pinned_as_of_does_not_freeze_week`, which belongs to U7b.
    - `test_title_states_as_of`.
    - `test_compose_sections_in_order`.
    - `test_facts_failure_marks_risk_section_unavailable`.
    - `test_uncomputed_risks_never_say_none`.
    - `test_capped_line_counts_strictly_above_cap`.
    - `test_committee_none_marks_unavailable`.
    - `test_unsolved_committee_section_unavailable`. The composer receives `committee_load=None`, as
      `load_schedule` returns for an unsolved status.
    - `test_brief_has_no_per_contract_amount`.
    - `test_brief_carries_no_object_or_bidder`.
    - `test_filter_for_restricted_drops_risk_and_committee`.
- **Done when:** both files are green.

### U7b: brief generation and reading

- **Module:** `insights`
- **Depends on:** U5, U6, U7a
- **Files:**
  - `insights/weekly_brief_job.py` (new).
  - `insights/tests/test_weekly_brief.py`: append only, after U7a's tests.
- **Change:**
  - `generate(now=None)`:
    1. `now = now or datetime.now(UTC)`.
    2. Compute `week_start = brief_week(now)` and `as_of = facts_as_of(now, get_settings().as_of)`. AS_OF never
       changes the week (rule 8).
    3. Return `exists` if the store already has the week.
    4. Build the dashboard with `dashboard.build(DashboardFilters(), include_risk=True, as_of=as_of)`.
    5. Get the facts from `proc_assistant.contract.gather_briefing_facts(as_of)`. On an exception, use `None`
       and log the class name.
    6. Compose, then `insert_if_absent`, and return `created` or `exists`.
  - `read(week_start, include_risk)`:
    - No week: the latest brief, or `status="none"`.
    - A given week: the stored brief, or raise `LookupError` when it is absent.
    - A `week_start` that is not a Monday raises `ValueError`.
    - The returned brief is always passed through `filter_for`.
- **Tests:** appended to `test_weekly_brief.py`, using a memory store via `brief_store`:
  - `test_second_run_returns_exists_and_keeps_first`.
  - `test_concurrent_insert_one_wins`.
  - `test_generate_uses_tunis_week`.
  - `test_pinned_as_of_does_not_freeze_week`.
  - `test_generation_sends_nothing` (rule 10, through real generation).
  - `test_read_latest_none`.
  - `test_read_missing_week_lookup_error`.
  - `test_read_non_monday_value_error`.
  - `test_read_filters_for_restricted`.
- **Done when:** `pytest modules/insights -rs` is green.

### U8: brief route and access

- **Module:** `platform/app` and the insights HTTP adapter
- **Depends on:** U5, U7b
- **Files:**
  - `insights/adapters/http.py`: lines 1-34. Add the route below the existing one.
  - `app/access.py`: line 111. Add `("GET", "/dashboard/rassed/brief"): READ_TENDERS` after it.
  - `app/tests/test_access.py`: add the same literal after line 262 as `_READ`, and add 1 to the sum on line
    291. Use whatever the sum is on main at build time, plus 1.
  - `app/tests/test_api_weekly_brief.py` (new).
  - `app/tests/test_api_rassed_dashboard.py`: append the tests.
- **Change:**
  - Add `GET /dashboard/rassed/brief?week=YYYY-MM-DD` with `response_model=BriefResponse`.
  - The `week` parameter has a max length of 10 and must match `^\d{4}-\d{2}-\d{2}$`.
  - Errors:
    - 401 without a user.
    - 422 when `week` is malformed or not a Monday.
    - 404 on `LookupError`.
    - 503 on `InsightsUnavailable`, with no message detail.
  - `include_risk = has_any_role(user, RISK_READERS)`.
- **Tests:**
  - `test_api_weekly_brief.py`:
    - The two rule 4 tests.
    - `test_none_when_empty`.
    - `test_404_missing_week`.
    - `test_422_not_monday`.
    - `test_503_store_unavailable`.
    - `test_refused_without_session`.
  - `test_api_rassed_dashboard.py`:
    - `test_restricted_reader_gets_no_committee_load`.
    - `test_restricted_reader_gets_penalties_and_budget`.
    - `test_full_body_with_four_series_passes_confidentiality`: a planning reader's body, with all four series
      present, passes the **unchanged** `CONFIDENTIAL_KEYS` check (line 19). That list is not edited.
- **Done when:** `pytest app/tests/test_access.py app/tests/test_api_weekly_brief.py
  app/tests/test_api_rassed_dashboard.py -rs` is green.

### U9: the Monday job

- **Module:** `platform/app`
- **Depends on:** U2, which provides the contract name. The function is monkeypatched in the tests.
- **Files:**
  - `app/worker.py`: the `beat_schedule` dict at lines 23-28, plus a new task after `nightly_summaries` at
    lines 128-131.
  - `app/tests/test_weekly_brief_job.py` (new).
- **Change:**
  - Beat entry: `"rassed-weekly-brief": {"task": "insights.weekly_brief", "schedule": crontab(day_of_week=1,
    hour=7, minute=30)}`.
  - Task `@celery.task(name="insights.weekly_brief")`, `def weekly_brief() -> dict`: a lazy import of
    `generate_weekly_brief`, returning `.model_dump(mode="json")`.
  - No autoretry.
  - Touch nothing else in the file. Another session may edit it.
- **Tests:** `test_weekly_brief_job.py`:
  - `test_beat_entry_monday_0730_tunis`: `day_of_week == {1}`, `hour == {7}`, `minute == {30}`,
    `celery.conf.timezone == "Africa/Tunis"`, and the task is registered.
  - `test_task_calls_contract`: the contract function is monkeypatched. This test checks the wiring only;
    the never-sent rule is tested through real generation in U7b and U10.
  - `test_runs_after_daily_alerts`: the hour and minute come after `rassed-daily-alerts`.
- **Done when:** `pytest app/tests/test_weekly_brief_job.py app/tests/test_morning_briefing_job.py
  app/tests/test_insights_wiring.py -rs` is green.

### U10: the Monday job end to end, sending nothing

- **Module:** `platform/app`
- **Depends on:** U7b, U9
- **Files:** `app/tests/test_weekly_brief_job.py`: append only, after U9's tests.
- **Change:** add `test_job_end_to_end_sends_nothing`, with no production code.
  - Fake the data contracts at their boundary: `proc_contracts` through the in-memory repository, and
    `proc_execution`, `proc_or.schedule` and `gather_briefing_facts` by monkeypatch.
  - Monkeypatch `proc_contracts.contract.send_briefing`, `notify_alerts`,
    `proc_assistant.contract.run_morning_briefing` and `speak_morning_briefing` to raise.
  - Use a memory brief store through `brief_store`.
  - Run `worker.weekly_brief.run()` twice. Assert `created`, then `exists`, and exactly one stored brief.
- **Done when:** `pytest app/tests/test_weekly_brief_job.py -rs` is green.

### W1: web types and catalogues

- **Module:** `web/`
- **Depends on:** U2. Its test parses `insights/contract.py`.
- **Files:**
  - `web/lib/rassed-dashboard.ts`: extend `RassedDashboard` and `HEADING_KEYS`, and add the series types.
  - `web/lib/weekly-brief.ts` (new): the `BriefResponse` and `WeeklyBrief` types.
  - `web/messages/fr.json`.
  - `web/messages/ar.json`.
  - `web/tests/dashboard-messages.test.ts`: `PARAMS` from line 18, and the length on line 76, which becomes 30.
  - `web/tests/rassed-dashboard.test.ts`: lines 92-94. The test title and the two counts of 19 become 30.
    This is the sixth file, a three-line edit, kept here because it moves with `HEADING_KEYS`.
- **Change:**
  - Mirror the contract's types. Decimals are `string`.
  - Add the 11 heading keys to `HEADING_KEYS` in the Python order.
  - Add these messages in both languages:
    - `charts.headings.{committee,penalty,budget,zones}.*`. Arabic needs all six plural branches for every
      numeric param.
    - `charts.basis.sample`: "Données d'exemple" / "بيانات تجريبية".
    - `charts.basis.observed`: "Données du suivi AFI" / "بيانات متابعة الوكالة".
    - `charts.committee.{title,capacity,used,currentPractice,assumption,restricted,unavailable}`.
      `assumption` reads "Capacité et calendrier des séances : hypothèses à confirmer avec l'AFI".
    - `charts.penalty.{title,cap,overflow,cappedLegend,share,days,notComputable,unavailable,contractual}`.
      - `cap` reads "Plafond {cap} %" / "السقف {cap}٪", with the number passed in.
      - `cappedLegend` reads "Pénalité ramenée au plafond" / "غرامة أُرجعت إلى السقف".
      - `share` reads "Part de la valeur du marché (%)" / "النسبة من قيمة الصفقة (٪)".
      - There is no per-contract amount key.
    - The heading `charts.headings.penalty.late` reads "{late} marchés en retard, dont {capped} au-delà du
      plafond", with the Arabic plural forms. It never says "au plafond".
    - `charts.budget.{title,committed,paid,portfolioNote,unavailable}`. `portfolioNote` reads "Totaux du
      portefeuille d'exemple" / "مجاميع المحفظة التجريبية".
    - `charts.zones.{title,schematic,classes.{no_activity,on_track,late,critical},thresholdNote,unsetZone}`.
      `thresholdNote` reads "Seuil interne recommandé : la moitié des lots en cours".
    - `brief.{title,none,unavailable,generatedOn,notSent,restrictedNote}`.
  - Extend `PARAMS` with the params listed in "Builders and loaders".
- **Tests:** `dashboard-messages.test.ts`, extended, passes. Add `test basis labels exact` asserting the fr and ar
  strings above.
- **Done when:** `npm run typecheck && npm test -- dashboard-messages` is green.

### W2: basis badge

- **Module:** `web/`
- **Depends on:** W1
- **Files:**
  - `web/components/rassed/basis-badge.tsx` (new).
  - `web/components/rassed/basis-badge.css` (new).
  - `web/tests/basis-badge.test.tsx` (new).
- **Change:**
  - Write a server component `BasisBadge({basis, t})` that renders `<span className="basis-badge"
    data-basis={basis} data-testid="basis-badge">`.
  - The text is `t("charts.basis.<basis>")`.
  - Use no colour alone: the text is always present.
- **Tests:** renders fr and ar for both bases with the exact strings, and adds no `"use client"`.
- **Done when:** `npm test -- basis-badge` is green.

### W3: committee load chart

- **Module:** `web/`
- **Depends on:** W1, W2
- **Files:**
  - `web/components/rassed/committee-load-chart.tsx` (new).
  - `web/components/rassed/committee-load-chart.css` (new).
  - `web/tests/committee-load-chart.test.tsx` (new).
- **Change:**
  - `<figure data-testid="chart-committee">` holds one column per session (`rect[data-state]`), a
    second thin column for `current_practice_used` when it is not null, and a capacity step line
    (`path[data-series="capacity"]`) across each session's slot at `capacity`.
  - Add the `BasisBadge`, the `simulé` note, the `assumption` note, and a `DataTable` in `<details>`.
  - Props `{series: CommitteeLoad | null, riskAccess, locale, t}`:
    - `null` with `riskAccess === "restricted"` shows the `restricted` note.
    - `null` with full access shows `unavailable`.
  - Use RTL through `linearScale(..., dir)`, following `signed-chart.tsx`.
- **Tests:**
  - `test_capacity_line_at_capacity_height`: the line's y equals the y of a column whose `used == capacity`.
  - `test_full_column_state`.
  - `test_restricted_note`.
  - `test_unavailable_note`.
  - `test_rtl_mirrors_x`.
  - `test_has_sample_badge_fr_and_ar`.
  - `test_empty_heading`.
- **Done when:** `npm test -- committee-load-chart` is green.

### W4: penalty exposure chart

- **Module:** `web/`
- **Depends on:** W1, W2
- **Files:**
  - `web/components/rassed/penalty-chart.tsx` (new).
  - `web/components/rassed/penalty-chart.css` (new).
  - `web/tests/penalty-chart.test.tsx` (new).
- **Change:**
  - `<figure data-testid="chart-penalty">` holds horizontal bars, one per `PenaltyBar`.
  - The solid part runs to `penalty_percent`. When `capped`, a hatched overflow runs from `cap_percent` to
    `uncapped_percent`, labelled `overflow` ("au-delà du plafond, non dû").
  - Draw one vertical cap line (`line[data-series="cap"]`) at `cap_percent`, labelled with `charts.penalty.cap`
    and the `contractual` kind.
  - The x domain is `0..niceMax(max(cap_percent * 1.2, max uncapped_percent))`.
  - Bars with `capped` carry `data-capped="true"` and the `cappedLegend` legend.
  - Add the `DataTable` (ref, days late, share, uncapped share, capped yes or no; no amounts), a note for
    `not_computable` when it is greater than 0, the `BasisBadge`, and the `unavailable` note for `null`.
- **Tests:**
  - `test_cap_line_x_equals_bar_end_at_cap`: a bar with `penalty_percent == cap_percent` ends exactly on the
    line.
  - `test_overflow_only_when_capped`.
  - `test_no_overflow_exactly_at_cap`: `uncapped_percent == cap_percent` and `capped=false` give no overflow.
  - `test_overflow_just_above_cap`.
  - `test_not_computable_note`.
  - `test_has_sample_badge_fr_and_ar`.
  - `test_empty_and_none_late_headings`.
  - `test_rtl`.
- **Done when:** `npm test -- penalty-chart` is green.

### W5: budget chart

- **Module:** `web/`
- **Depends on:** W1, W2
- **Files:**
  - `web/components/rassed/budget-chart.tsx` (new).
  - `web/components/rassed/budget-chart.css` (new).
  - `web/tests/budget-chart.test.tsx` (new).
- **Change:**
  - Adapt `signed-chart.tsx`: two `polyline`s, `data-series="committed"` and `data-series="paid"`, over
    `points`.
  - Add end labels, the `DataTable`, the `BasisBadge`, and the `unavailable` note.
- **Tests:**
  - `test_two_polylines_same_point_count`.
  - `test_paid_below_committed_in_y`.
  - `test_empty_draws_no_polyline`.
  - `test_has_sample_badge_fr_and_ar`.
  - `test_rtl`.
- **Done when:** `npm test -- budget-chart` is green.

### W6: zone progress map

- **Module:** `web/`
- **Depends on:** W1, W2
- **Files:**
  - `web/components/rassed/zone-map.tsx` (new).
  - `web/components/rassed/zone-map.css` (new).
  - `web/tests/zone-map.test.tsx` (new).
- **Change:**
  - `<figure data-testid="chart-zones">` holds an SVG tile grid: one row per governorate, in the server
    order, and one `rect[data-class]` tile per zone with a text label.
  - Tiles have a fixed size and wrap after 6 per row.
  - Add a legend of the four classes with text, the `schematic` note, `thresholdNote`, `unsetZone` with
    `unset_zone_lots` when it is greater than 0, the `BasisBadge` (observed), and the `DataTable`.
  - The zone filter link on a tile uses `dashboardHref` from `web/lib/rassed-dashboard.ts`.
- **Tests:**
  - `test_one_tile_per_zone_with_class`.
  - `test_legend_has_text_for_each_class`.
  - `test_unset_zone_note`.
  - `test_observed_badge_fr_and_ar`.
  - `test_rtl_starts_right`.
- **Done when:** `npm test -- zone-map` is green.

### W7: weekly brief panel

- **Module:** `web/`
- **Depends on:** W1, W2
- **Files:**
  - `web/components/rassed/weekly-brief.tsx` (new).
  - `web/components/rassed/weekly-brief.css` (new).
  - `web/tests/weekly-brief.test.tsx` (new).
- **Change:**
  - Write a server component `WeeklyBriefPanel({response: BriefResponse | null, locale, t})` that renders
    `<section data-testid="weekly-brief">`.
  - It shows `title_{locale}`, each section's `title_{locale}` and its lines' `text_{locale}`, `footer_{locale}`,
    and `brief.generatedOn` with `generated_at`.
  - `null` shows `brief.unavailable`, and `status === "none"` shows `brief.none`.
  - `brief.notSent` is always shown.
- **Tests:**
  - `test_renders_ar_text_rtl`.
  - `test_none_state`.
  - `test_unavailable_state`.
  - `test_not_sent_note_always`.
  - `test_no_section_when_filtered`.
- **Done when:** `npm test -- weekly-brief` is green.

### W8: page integration and smoke

- **Module:** `web/` and `scripts/docker`
- **Depends on:** W3, W4, W5, W6, W7, U8
- **Files:**
  - `web/app/[locale]/(rassed)/rassed/page.tsx`: lines 1-70.
  - `web/tests/rassed-page.test.ts`.
  - `scripts/docker/smoke.sh`: lines 291-306 after the rebase.
  - `scripts/docker/smoke_pages.py`: lines 190-193.
- **Change:**
  - In the page, add a second fetch, `apiGet<BriefResponse>("/dashboard/rassed/brief")`, in its own try/catch.
    `ApiUnavailable` and any 503 give `null`, and other errors are rethrown as today.
  - Add four tiles after the plan-gap tile:
    - `tile-half` for committee and penalty.
    - `tile-half` for budget.
    - `tile-half` for zones.
  - Add a `tile-full` for the brief panel.
  - In `rassed-page.test.ts`, allow exactly the two endpoints `/dashboard/rassed?` and
    `/dashboard/rassed/brief`.
  - In the smoke:
    - Add `penalty`, `budget` and `zones` to `TITLES`, and `charts.basis.sample` to `rassed_texts`. Leave
      `committee` out, because the smoke role may be restricted.
    - Add `"chart-penalty"`, `"chart-budget"`, `"chart-zones"` and `"weekly-brief"` to `NESTED`.
    - Add `{"chart-penalty": {"svg": 1, "line": 1}}` to `AT_LEAST`, for the cap line.
- **Tests:** `rassed-page.test.ts`, updated. Also run `npm run build`.
- **Done when:** `npm run typecheck && npm test && npm run build` is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U1b, U2 | No dependency. Three modules (`proc_rules`, `proc_or`, `insights`), no shared file. |
| 2 | U3, U4, U6, U7a, U9, W1 | Each needs only U2. Their files are disjoint. `store.py`, the migration and `test_migrations_all.py` belong to U6 only, `worker.py` to U9 only, and the web files to W1 only. |
| 3 | U5, W2 | U5 needs U1, U1b, U3 and U4. W2 needs W1. Disjoint files: `test_dashboard_context.py` belongs to U5 only. |
| 4 | U7b, W3, W4, W5, W6, W7 | U7b needs U5, U6 and U7a. Each web unit needs W1 and W2 and owns its own three files. |
| 5 | U8, U10 | U8 needs U5 and U7b. U10 needs U7b and U9, and appends to `test_weekly_brief_job.py`, which no other unit of this wave touches. |
| 6 | W8 | W8 needs W3 to W7 and U8, which is in wave 5 (audit round 1). |

Shared files and their single owner: `insights/contract.py` belongs to U2, `app/access.py` and
`app/tests/test_access.py` to U8, and `app/worker.py` to U9. `app/tests/test_weekly_brief_job.py` belongs to
U9, then U10 appends to it in a later wave. `insights/migrations/`, `insights/store.py` and
`kernel/tests/test_migrations_all.py` belong to U6. `proc_or/contract.py` belongs to U1b, and
`insights/tests/test_weekly_brief.py` to U7a, then U7b appends to it in a later wave. `web/messages/*.json`, `web/lib/rassed-dashboard.ts` and `web/tests/dashboard-messages.test.ts`
belong to W1, and `page.tsx` to W8. No unit touches `pyproject.toml`, `app/api.py` or `web/package.json`: the
insights router is already mounted at `app/api.py:76-85`, and no dependency is added.

## Test strategy

- **Spec, tests, code.**
  - The rules in Approach are numbered, and each names the tests that fail if it breaks.
  - The boundary tests asked for are these:
    - The 5% cap at, just below and just above (ruling 4):
      - U3: `test_exactly_at_cap`, `test_one_millime_under_cap`, `test_one_millime_over_cap` and
        `test_end_to_end_with_proc_rules`.
      - U7a: `test_capped_line_counts_strictly_above_cap`.
      - W4: `test_no_overflow_exactly_at_cap`, `test_overflow_just_above_cap` and
        `test_cap_line_x_equals_bar_end_at_cap`.
    - Failure is never reassuring (ruling 2): `test_unsolved_schedule_is_unavailable`,
      `test_uncomputed_risks_never_say_none` and both `test_zero_value_contract_not_computable` tests.
    - The real Tunis week under a pinned AS_OF (ruling 3): `test_pinned_as_of_does_not_freeze_week`.
    - The capacity line: U4 `test_used_equal_capacity_is_full` and W3
      `test_capacity_line_at_capacity_height`.
    - Empty data: the `*.empty` heading tests in U3, U4 and W3 to W6, plus U7b `test_read_latest_none`.
    - A Monday at Tunis midnight: U7a `test_monday_tunis_midnight` and `test_one_second_before_tunis_midnight`.
- **Commands.**
  - From `platform/`: `lint-imports`, then `pytest -rs`.
  - From `web/`: `npm run typecheck && npm test && npm run build`.
- **Without AFI data.** Every test here runs on fakes or on the synthetic data that `platform/conftest.py`
  generates. None is marked `afi_data`.
  - The SQL store tests are `integration` and run in CI with PostgreSQL.
  - `EXECUTION_STORE=memory` is already set by `platform/conftest.py:30`.
- **Not deterministic.** The real CP-SAT duration is not tested. `test_schedule_time_limit_bounded` checks only
  that the bound is passed. The image smoke after W8 and a browser check of the dashboard in both languages
  cover the rest.

## Edge cases

- **No sample contract.** `budget.empty` and `penalty.empty` apply, no polyline or bar is drawn, and the badge
  stays.
- **A sample payment dated after `as_of`.** It is not counted. The sample file has one such payment.
- **A payment on `as_of` itself.** It is counted.
- **A contract that starts after `as_of`.** It is left out with its payments.
- **A contract with a value of 0.** It gives no share and no division, is counted as not computable, and the
  note says so.
- **A schedule that ends `UNKNOWN`, `INFEASIBLE` or `MODEL_INVALID`, or times out without a solution.** It is
  unavailable: the chart says so, and the brief writes `committee.unavailable`. It is never shown as zero load.
- **Open lots whose risk cannot be computed.** The brief says how many are unknown and never writes
  "Aucun lot à risque critique".
- **A penalty exactly at the cap, one millime over, and far over.** Rule 2 covers these.
- **Committee sessions.**
  - With `used == capacity`, the session is full.
  - With no session in the horizon, the heading is `committee.empty`.
  - When `current_practice` is `None`, `current_practice_used` is `None` and no thin column is drawn.
  - When the solver status is not optimal, the result is still drawn, and the status is shown in the table.
- **Zones.**
  - A lot with no zone is counted, never placed.
  - A lot with a zone but no governorate is put in the "no governorate" row, which comes last.
  - Exactly half the lots expired is critical.
  - A zone with only signed lots has class `no_activity`.
  - The zone filter leaves one tile.
- **Brief timing.**
  - A run on Sunday 23:59:59 in Tunis falls in the previous week. Monday 00:00:00 in Tunis is the new week.
  - A second run, and two concurrent runs, leave one stored brief.
  - A pinned `AS_OF` does not change the week: each real Monday creates its own brief, whose title states the
    pinned facts date.
- **Brief reading.**
  - With no brief stored, the response has `status="none"` and the panel shows the "none" state.
  - When the store is unreachable, the route returns 503, the panel shows "unavailable", and the charts still
    render.
- **A restricted reader** gets no committee chart, no risk or committee brief section, and no `risk_display`
  anywhere.

## Project rules

- **Numbers from code.** All numbers are computed by Python and copied verbatim from the contract that owns them.
  No model is called. The templates carry no digit (rule 1), and the web only places and formats the server's
  values.
- **Humans decide.** The brief is generated and stored, never sent (rule 10). Nothing is awarded, approved,
  signed, notified or paid. The penalty chart shows exposure only, and a penalty letter stays a draft behind
  `proc_execution`'s existing route.
- **Data protection.**
  - Nothing reaches a model.
  - The brief carries no tender object, bidder, offer or estimate (rule 11).
  - The sample contracts are invented and labelled.
  - The zone names appear only on the dashboard, where the filters already show them, and never in the brief.
- **Citations.**
  - The cap is shown with its kind ("contractuel") and `rule_id` (`late_penalty`), as `proc_rules` returns it.
  - The zone threshold is labelled an internal recommendation, and the committee capacity an assumption.
- **Languages.** Every string is in fr and ar, with Arabic RTL through `dir`. Badges and notes carry text, not
  colour alone.
- **Module boundaries.** `insights` gains imports of `proc_execution.contract`, `proc_rules.contract` and
  `proc_assistant.contract`. All are allowed by `pyproject.toml:77-98`. `proc_assistant` does not import
  `insights`, and `lint-imports` gates this.
- **Sample labelling.** Every chart built on sample data carries the badge, and the zone map carries its own
  "observed" badge (see the open questions).

## Interaction surface

- **`RassedDashboard` consumers.** These are `web/app/[locale]/(rassed)/rassed/page.tsx:29`,
  `web/lib/rassed-dashboard.ts`, `app/tests/test_api_rassed_dashboard.py`,
  `app/tests/test_dg_synthesis_parity.py:109,124`, `insights/tests/test_contract.py` and
  `test_dashboard_context.py`.
  - The new fields are optional, so these stay valid.
  - The parity test now also runs `proc_or.schedule` (bounded at 3 s) and `proc_execution`. U5 checks it stays
    green.
- **`proc_execution.contract`.** `list_contracts` and `penalty_lines` are read only. They are already used by
  `proc_assistant/tools.py`, and nothing in them changes.
- **`proc_or.contract.schedule`.** It is read only, with a bounded time limit. It is already used by `POST
  /or/schedule` and the seances screen (`web/app/[locale]/(rassed)/rassed/seances`).
- **`proc_assistant.contract.gather_briefing_facts`.** It is read only. It is also used by the morning briefing
  (`app/worker.py`, the `proc_assistant.morning_briefing` task).
- **`proc_rules.contract`.** It gains one export, and no behaviour changes.
- **`proc_or.contract.ScheduleRequest`.** It gains an optional `as_of` with default `None`. Existing callers are
  unchanged: `POST /or/schedule`, `proc_or`'s what-if and backtest, and the seances screen. The proc_or tests
  stay green.
- **Schema.** There is one new table, `insights.weekly_brief`, created by migration `insights_0003`. Readiness
  (`app/readiness.py`) requires the migration head, so a deploy must run `python -m kernel.migrations upgrade`
  as it does today.
- **Roles.**
  - Both routes are `READ_TENDERS`.
  - The committee series and the risk and committee brief sections are restricted to `RISK_READERS`.
  - A role without access gets a 403 from the global guard. A restricted reader gets the redacted variant.
- **Jobs.**
  - There is one new beat entry, on Mondays at 07:30 Tunis.
  - `test_morning_briefing_job.py:71-76` iterates over every beat entry and is unaffected, because the task
    differs.
  - The session planning #35 may edit `app/worker.py`. U9 adds one dict entry and one task and keeps the diff
    minimal, so a textual merge is trivial.
- **Access count.** `len(LITERAL_MATRIX) == len(POLICY)` gains exactly 1. Other sessions merge routes
  continuously, so U8 adds 1 to the value on main when it is built and rebases before shipping.
- **Screens.** These are `/fr/rassed` and `/ar/rassed`, with four new tiles and the brief panel. `tile-half`
  stacks to one column at narrow widths under the existing `.dash-grid` rules. The smoke checks the new
  markers.

## Risks and open questions

- **Non-blocking: the zone map is labelled "observed", not "sample".** The issue's `Done when` says "each chart
  is marked as sample data". The ruling scopes the label to charts built on #57's sample data. The sample
  contracts carry no zone and no link to a lot, so the zone map is computed from AFI's tender tracking, and
  calling it sample data would be false. The plan therefore gives every chart a basis badge: three read "Données
  d'exemple" and the zone map reads "Données du suivi AFI".
  - Assumption if this is not answered: the plan as written.
  - If the decision-maker wants the zone map built on sample data instead, U4 and W6 change their input.
    Nothing else changes.
- **Non-blocking: the map is schematic.** There is no boundary geometry in the repository and none with a known
  licence (see Rejected). Assumption: a tile map labelled "Carte schématique". A geographic base map is a
  follow-up issue.
- **Non-blocking: committee load is a projection.** It comes from `proc_or`'s plan over the next 180 days, on
  an assumed calendar (every 14 days) and an assumed capacity (5). AFI records no session dates. It is labelled
  as sample data and simulated, with the assumption note.
- **Non-blocking: the dashboard pays for one bounded CP-SAT run per load for planning roles.** The run is
  bounded at 3 s. If it proves slow in the image, a later change can cache the schedule per `as_of`. The series
  contract would not change.
- **Open blocker issues:** none. #74, #57, #51 and #137 are closed or merged.

## Verification

1. Gates: from `platform/`, `lint-imports` and `pytest -rs`. From `web/`, `npm run typecheck && npm test && npm
   run build`.
2. Real path, with `docker compose up` and migrations applied:
   1. Sign in as `director_general` and open `/fr/rassed`. Four new tiles show, three with "Données d'exemple"
      and the zone map with "Données du suivi AFI". The cap line reads "Plafond 5 %".
   2. From `platform/`, run `python -c "from app.worker import weekly_brief; print(weekly_brief.run())"` twice.
      (`celery ... call` prints only a task id.) The first returns `created`, the second
      `exists`.
   3. `GET /dashboard/rassed/brief` returns the brief, and the panel shows it in French and, under `/ar/rassed`,
      in Arabic right to left.
   4. Sign in as `finance`. There is no committee chart, and the brief has no risk or committee section.
3. These would indicate a regression after merge:
   - the smoke failing on the new markers;
   - a second row for the same week in `insights.weekly_brief`;
   - any outbound message on a Monday at 07:30.

## Out of scope

- Sending the brief by email, Telegram or any channel. That is a notification and needs a person (BF18), so it
  is a separate issue if wanted.
- A geographic base map, which needs a boundary file with a licence. It is a follow-up issue.
- Recorded commission sessions and a capacity rule in the catalogue. These depend on AFI's data and note.
- Linking the sample contracts to real lots.
- Article 103 payment scheduling (R2-11).
- Caching the schedule.

## Design review

### Round 1 (Codex `gpt-6.1-sol`, effort `max`; decision-maker's ruling posted on #77)

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** SOUND WITH FIXES.
- **No blocker.** The plan was rebased onto `origin/main` (`e432699`), and the moved line anchors were
  re-derived: `access.py:111`, `test_access.py:262` and `291`, `smoke.sh:291-306`.

**Raised and fixed**

1. **A sample amount per contract conflicts with the confidentiality test** (audit). The test is
   `test_api_rassed_dashboard.py:19`, which forbids `amount` keys.
   - Ruling 1 applies: `PenaltyBar` now carries only shares (`penalty_percent`, `uncapped_percent`), `capped`,
     `days_late`, `state`, `ref` and `rule_id`.
   - The penalty total was removed from the series and from the brief.
   - The budget keeps portfolio totals under `committed`, `paid`, `committed_total` and `paid_total`.
   - `CONFIDENTIAL_KEYS` stays unchanged. U8's `test_full_body_with_four_series_passes_confidentiality` and U3's
     `test_no_amount_key_serialized` enforce it.
2. **The exact-cap wording miscounted equality** (audit and red team). The cause is `proc_rules/service.py:127`,
   where `capped = raw > cap`.
   - Ruling 4 applies: `capped_count` is exactly proc_rules' flag.
   - The wording became "au-delà du plafond ... ramenée au plafond" in the heading, the brief line and the
     legend. No count says "au plafond".
   - The tests cover at, just below and just above the cap in U3, U7a and W4 (rule 2).
3. **An unsolved schedule became zero load** (red team). The cause is `scheduler.py:90-97`. Ruling 2 applies:
   `load_schedule` returns `None` unless the status is `OPTIMAL` or `FEASIBLE`. Tests:
   `test_unsolved_schedule_is_unavailable` and `test_unsolved_committee_section_unavailable`.
4. **Unknown risks became "no critical lot"** (red team). The cause is `morning_briefing.py:247`.
   - Ruling 2 applies: the composer uses `uncomputed_total`.
   - The new lines `risk.criticalAmongComputed` and `risk.uncomputed` were added, and `risk.none` is written
     only when nothing is unknown.
   - Test: `test_uncomputed_risks_never_say_none`.
5. **A zero-value contract divided by zero** (red team). The cause is `proc_execution/service.py:84`.
   - Ruling 2 applies: such a contract is counted in `not_computable` in both series, and the builders guard the
     division themselves.
   - `dashboard.py` also isolates a builder failure.
   - Tests: both `test_zero_value_contract_not_computable` tests and `test_builder_failure_leaves_other_series`.
6. **A pinned `AS_OF` froze the weekly key** (red team). The cause is `.env.example:55`.
   - Ruling 3 applies: `brief_week(now)` uses only the real Tunis date, and `facts_as_of` carries AS_OF.
   - The title states the facts' date.
   - Tests: `test_pinned_as_of_does_not_freeze_week` and `test_title_states_as_of`.
7. **The committee schedule lost the brief's date** (audit). The cause is `ScheduleRequest` having no `as_of`
   (`proc_or/contract.py:194-196`).
   - The new unit U1b adds an optional `as_of` and passes it to the existing `build_context(..., as_of=)`.
   - U5 passes `ctx.as_of`.
   - Tests: `test_sessions_start_from_request_as_of` and `test_as_of_passed_through`.
8. **The heading-count tests were omitted** (audit). `insights/tests/test_contract.py:22-23` was added to U2,
   and `web/tests/rassed-dashboard.test.ts:92-94` to W1. W1 now touches six files, one of them a three-line
   edit.
9. **The migration inventory was omitted** (audit). `kernel/tests/test_migrations_all.py:54` was added to U6,
   which now touches six files.
10. **Existing `load_context` doubles would raise `TypeError`** (audit). The doubles are at
    `test_dashboard_context.py:435,457`, and that file was added to U5.
11. **The never-sent test bypassed generation** (audit).
    - The U9 test is now wiring only.
    - U7b's `test_generation_sends_nothing` runs the real generator.
    - The new unit U10 runs `worker.weekly_brief.run()` end to end under raising notifier monkeypatches.
12. **W8 shared a wave with its dependency U8** (audit and red team). W8 moved to wave 6, and U10 sits in wave
    5 with U8.
13. **The verification command returned a task id** (audit). It is now `weekly_brief.run()` through
    `python -c`.

**Raised and rejected:** none. Every finding was confirmed against the code and fixed.

**Could not be checked** (by either run, and not by the planner either): the behaviour of the unbuilt code.
That covers SQL concurrency of `insert_if_absent`, the real CP-SAT duration under the 3 s bound, and the
Docker, smoke and browser rendering. These are covered by the named tests, the image smoke (W8) and the
`/implement-plan` browser check.
