# Rassed: dashboard with the four phase 1 charts and the watchlist

- **Issue:** #74 (kata `qq2j`)
- **Status:** Draft, revised after audit rounds 1 and 2
- **Kind / product:** features · rassed
- **Base:** `origin/main` at `22b8a02` (rebased; nothing this plan cites changed since `51d2827`)
- **Branch / worktree:** `issue-74-dashboard-charts-watchlist`, `AFI-wt/issue-74-dashboard-charts-watchlist`
- **Modules touched:** `platform/modules/insights`, `platform/modules/proc_or` (two contract functions, no change to the risk code), `platform/app` (route wiring, access), `web/`, `scripts/docker/` (smoke)
- **Plan item:** R1-11, R1-17, R1-18 (with the R1-12 dashboard layout of section 6.1)
- **Date:** 2026-11-28

## Context

The Rassed dashboard today is a ledger of four counters and an alert list, computed in TypeScript from
`/tenders` and `/alerts`. The project plan (section 6.1 of `docs/PLAN.md`, the specification for this issue)
asks for four charts that the Director General reads first: the offer-validity timeline (one bar per lot from
opening to J120, a simulated signature band, overrun bars on top), signed tenders plan versus reality, duration
per step, and planned versus actual per tender with a step selector; plus a watchlist with a small 120-day dial
per row, filters (period, zone, procedure, directorate), a "see the data" table behind each chart, and a time
axis mirrored in Arabic.

The decision-maker ruled before planning: every figure, series, percentile, count and heading sentence is
computed by code on the server and is testable; the page calls no model; headings are templates filled by
code; anything derived from thin data is labelled "simulé" in both languages; the web app draws, it does not
recompute. After audit round 1 the decision-maker added: the dashboard never fails because of one lot's data;
the risk-derived parts keep today's disclosure policy; the page shows only server numbers (no counting
animation). The `insights` module already owns the four dashboard views as contract stubs, so the series live
there, behind one typed route.

The repository is public: this plan, the tests and the fixtures describe data by its shape only. Tests use
the synthetic set generated at test time (`proc_importers/synthetic.py`, anchored on 2026-11-27) and
in-memory lots built by a helper; nothing from `data/` is read or copied.

## Current state

Back end:

- `platform/modules/insights/contract.py:17`: `PLANNED = ['expiry_watchlist', 'portfolio_status', 'bottlenecks', 'plan_vs_reality']`; the four functions (`contract.py:104-126`) delegate to `service.py:20-37`, which raise `NotImplementedError`. Their models (`WatchlistItem`, `PortfolioStatus`, `StepBottleneck`, `PlanGap`, `contract.py:20-50`) are unused. `insights/tests/test_contract.py:9-16` pins the stub status and the `NotImplementedError`.
- `insights` has no HTTP adapter; `platform/app/api.py:49-51` includes the routers of identity, contracts, or, rules, audit, drafts, execution only. Its only outside consumers are the worker (`platform/app/worker.py:17,39,97`: `CAPTURED_EVENTS`, `capture`, `rebuild_recent_summaries`), which this plan does not touch.
- `platform/modules/proc_contracts/contract.py:28-68` `TenderLot`: step dates `plan_month`, `tuneps_insertion`, `opening`, `sent_for_evaluation`, `evaluation_report`, `commission_submission`, `board_date`, `signature_date` (`:47`); milestones `j60, j90, j120, j120_minus_45`; `nature: str | None` (`:37`, ordinary / simplified / framework); `zone` (`:65`), `directorate` (`:67`, "set by a person only"); `status`. `list_tenders` (`:113`) filters on status and location only.
- J120 = opening + 121 days (`proc_rules/service.py:21-34`, catalogue `offer_validity_j120`). A lot is expired only when `days_left < 0` (`proc_contracts/service.py:460`, `proc_or/risk.py:87`); signing exactly on J120 is on time (`proc_or/risk.py:93`, `mean(sig > j120)`).
- `proc_contracts/contract.py:126` `list_plan() -> list[PlanItem]` with `kind: "tender" | "consultation"` and `planned: dict[step, "YYYY-MM" | None]`; the notification month is `planned["notify"]`. `contract.py:319` `match_plan() -> PlanMatchReport`: one `PlanMatch` per tracked tender with `status` confirmed / proposed / unmatched and `steps: list[StepGap]` (`contract.py:259-265`: `step, tracked_step, planned, actual, months_late`, positive = late). Only `publish`, `open_offers`, `purchasing_commission`, `send_to_markets_commission` have a tracked counterpart (`proc_contracts/plan_matching.py:19-24`). `contract.py:372` `list_alerts(as_of=None, levels=None, ...)`.
- `platform/modules/proc_or/contract.py:102-122` `LotRisk` carries `j120, days_left, risk, simulated, label, signature_p10/p50/p90` (`:116`); `contract.py:354` `open_lot_risks(settings)` builds its own context and simulates every open lot (`service.py:136-138`), through `_risks` (`service.py:119-120`), which calls `lot_risk` per lot with no error handling. `ORSettings` (`contract.py:27`): `n_runs=10_000`, `seed=42`. Draws are seeded per lot (`simulate.py`, `lot_uniforms`), so a lot's result does not depend on which other lots are simulated. `RunInfo` (`contract.py:125`) carries `thin_steps`, `observed_samples`, `data_anomalies`.
- **Crash on missing dates** (audit round 1, reproduced by both reviewers in memory): `proc_or/risk.py:81-93` `lot_risk` compares the simulated signature days with `j120` (`sig > j120`, `:93`) and runs `simulate_lot` (`:89`) without a guard; a published lot with no opening and no J120 raises `TypeError`, an open lot with no dates raises `AttributeError`. One such lot makes `open_lot_risks` fail for the whole portfolio.
- **Risk disclosure today:** `platform/app/access.py:57` `("GET", "/tenders/{n}/risk"): PLANNING`, with `PLANNING = {procurement_officer, committee_secretariat, director_general}` (`access.py:20`); `READ_TENDERS` (`access.py:17-19`) adds `evaluation_member`, `technical`, `finance`. `has_any_role(user, roles)` is in `modules/identity/contract.py:154`; the guard puts the user on `request.state.user` (`access.py:118`), read by adapters as in `proc_drafts/adapters/http.py:42-46`. Role sets mirrored in a module are kept equal to `access.py` by a test (`app/tests/test_api_drafts.py:106-108`).
- `platform/modules/proc_or/durations.py:10-40`: `TRANSITIONS` over `STEPS`, `THIN_SAMPLES = 5`; `observed_durations(lots, as_of)` returns per-step sorted day arrays and negative durations as `DataAnomaly` (`contract.py:71`). The deduplication key is `(tender n, start date, end date)` (`durations.py:34`): lots of one tender that crossed a step on the same two dates count once, lots of one tender with different dates count separately. It is not exposed by the contract.
- Today's date everywhere is `kernel.config.get_settings().today()` (`kernel/config.py:206`, `AS_OF` env, pinned to 2026-11-27 in pytest and in `.env.example`).

Web:

- `web/app/[locale]/(rassed)/rassed/page.tsx:24` fetches `/tenders` and `/alerts`; `:41` holds the only marker, `<section className="ledger" data-testid="rassed-dashboard">`, around the four ledger cells only. Counts come from `summarize`, `statusCounts`, `pipeline`, `watchlist`, `deadlineGauge` in `web/lib/dashboard.ts`: the browser side computes figures today. The ledger cells use `Counter` (`page.tsx:3,43,48,52,63`), a client component that resets the shown value to 0 and animates intermediate integers in the browser (`web/components/counter.tsx:25-36`); it is also used by the landing and sign-in pages, which this plan does not touch.
- `web/i18n/routing.ts`: locales `fr`, `ar`; `<html dir>` set from `lib/locale.ts`. Dates and numbers use `Intl` with `ar-TN` / `fr-TN` inline in four places, no shared helper. Node 22 ICU resolves `ar-TN` to Western digits (`numberingSystem: "latn"`, checked while planning); the plan keeps that decision.
- `web/messages/ar.json:67-68`: `dashboard.inProgress`, `dashboard.ofTotal` = a template with a single `{total}` placeholder (no plural form), so the smoke can fill it by replacement as it does in French.
- `web/tests/i18n.test.ts`: fr and ar have identical keys, none empty, every Arabic value contains Arabic script.
- `web/vitest.config.ts`: environment `node`, include `tests/**/*.test.ts` only; no jsdom, no component test.
- `web/package.json`: no chart library; `web/Dockerfile` runs `npm ci` from the tracked lock file and copies `app components i18n lib messages public`.
- `web/components/landing/offer-dial.tsx`: a fixed marketing dial with no value prop.

Verification:

- `.github/workflows/tests.yml`: Python job runs `lint-imports` then `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1` (a skip without `afi_data` fails, `kernel/pytest_skip_gate.py`); web job runs `npm ci`, typecheck, vitest, build; `images` job runs `scripts/docker/smoke.sh --no-build`.
- `scripts/docker/smoke.sh:266-269` builds the expected texts from `web/messages/fr.json` (`dashboard.inProgress`, `dashboard.ofTotal` with `21`); `:282` requires exactly 9 `PASS` lines. `scripts/docker/smoke_pages.py` reads raw server HTML (no JS), collects the text inside the `rassed-dashboard` element only, and ignores `script`, `style`, `template`. `platform/ops_tests/test_smoke.py:368` pins `len(web_calls) == 3`.
- `platform/app/access.py` `POLICY` is keyed `(METHOD, path template)`, unlisted routes denied. `platform/app/tests/test_access.py:228` hand-sums the route count (`18 + 2 + ... + 3`) against `LITERAL_MATRIX` (`:173-219`).
- In-memory test portfolios: `proc_contracts/adapters/memory.py:9` `InMemoryRepository`, used from `app/tests/test_insights_wiring.py:22-24` (app tests may import any module; module tests may not import another module's tests).

**What does not exist**

- No chart series, filter, heading or "see the data" output anywhere; the four insights views are stubs.
- No route for insights; no `insights/adapters/`.
- No contract function that simulates a chosen set of lots, and none that survives one lot failing.
- No per-step duration access through a contract (`durations.py` is internal to `proc_or`).
- No `procedure` field on a lot: the closest is `nature`. No "Difference" column is imported: the tracking sheet's plan-insertion date (`plan_month`) and TUNEPS insertion date are both there, the gap must be computed.
- Directorates are mostly unset; the synthetic set has no zone, directorate or confirmed plan link, and no AFI signature dates exist in the real data (`proc_or` assumes signature = board + 3 to 15 days).
- No chart component, no data-table component, no filter UI, no per-row dial, no shared formatter, no component test infrastructure.

## Approach

**Where the facts live.** All series are built in `insights`, which reads `proc_contracts.contract` and
`proc_or.contract` only (both allowed by `pyproject.toml` import-linter `modules.** -> modules.*.contract`).
One loader gathers everything once per request into a `DashboardContext`; six pure builders turn the context
into the summary, the four chart series and the watchlist. The four stub views are replaced by real contract
functions (one per chart, as R1-17 asks: "each chart reads a single contract function") plus one aggregate,
`rassed_dashboard(filters, include_risk)`, that the route calls so the simulation runs at most once per page load.

**One route.** `GET /dashboard/rassed` in a new `modules/insights/adapters/http.py`, policy `READ_TENDERS`
(the same as `/tenders` and `/alerts`, which the page uses today). Query parameters: `start`, `end`
(`YYYY-MM`), `zone`, `procedure`, `directorate`. It returns `RassedDashboard` (below). The web page makes one
call instead of two. The risk-derived parts are served only to the roles that read risk today (rule 9).

**Headings are keys and numbers, not sentences.** Each series carries `heading: Heading{key, params}` where
`key` is a closed `Literal` chosen by Python on the data (edge cases included) and `params` are integers or ISO
date / month strings computed by Python. The French and Arabic templates (ICU, with Arabic plural forms) live in
the web catalogues; the web fills them. This deviates in form from R1-17's "headings computed in French and
Arabic in insights": the choice of sentence and every number in it are made by the server and tested there; the
words stay in the catalogue that already holds every user-facing string. A web test ties the two (every
Python key has a template in both languages, with exactly the Python params as placeholders).

**Charts are server-rendered SVG, hand-written, because Recharts was probed and renders no SVG on the server.**
CLAUDE.md and R1-18 name Recharts, and the decision-maker ruled that the plan uses it unless it is shown unable
to meet the requirements. The probe below shows that it is: the smoke reads raw server HTML with no JavaScript,
and the component tests render in node, so a chart whose SVG exists only after hydration can be checked by
neither, and a reader without JavaScript sees nothing. Geometry is therefore computed in small pure functions
(`lib/chart-scale.ts`) from server values, and the components are server components taking the series and a
translator; vitest renders them with `react-dom/server` and checks the SVG and the tables, and the smoke checks
the chart elements in the HTML. The series contract would not change if the team later moves to a client
library.

*Recharts probe (2026-11-28, run in a throwaway copy of `web/` under `~/.cache`, removed afterwards):*

- Setup: the app's own lock file (`npm ci`, Next 16.4.x, React and React DOM 19.3.1), then
  `npm install --save-exact recharts@3.10.1` (MIT, published 2026-07-25), and the same again with `3.11.2`
  (the `latest` tag, published 2026-11-27). Recharts declares `react-is` as a peer dependency; because
  `web/.npmrc` sets `legacy-peer-deps=true`, npm did not install it, so it had to be added explicitly
  (`react-is@19.3.1`).
- APIs read from the installed type definitions before use: `BaseChartProps.width` / `height`
  (`types/util/types.d.ts`, "number or percent"), `responsive?: boolean` (default `false`, "renders the chart at
  the specified width and height"), `RenderableAxisProps.reversed?: boolean` (`types/util/types.d.ts:850`, used
  by `XAxisProps`, `types/cartesian/XAxis.d.ts:5`), `YAxisProps.orientation` (`types/cartesian/YAxis.d.ts:117`),
  `ReferenceLine` `x`. No module in `recharts/es6` carries a `"use client"` directive, so the probe chart was a
  `"use client"` component, the way the app would have to use it.
- Probe: a vertical `BarChart` with `width={600} height={240}` (no `ResponsiveContainer`), a numeric `XAxis`
  with `reversed`, a `YAxis` with `orientation="right"`, two stacked `Bar` with `isAnimationActive={false}`, a
  `ReferenceLine` labelled with a fixed text; and a `LineChart` of the same size with a reversed category axis.
- Result with `react-dom/server` `renderToStaticMarkup` in vitest, both versions: the output is only
  `<div width="600" height="240" class="recharts-wrapper" style="position:relative;cursor:default;width:600px;height:240px"></div>`.
  No `<svg>`, no `recharts-surface`, no bar rectangle, no axis tick text, no reference-line label.
- Result with the app's own `next build` (exit 0, page prerendered for `/fr/probe` and `/ar/probe`) then
  `next start` and an HTTP GET of `/ar/probe`: the HTML (18 487 bytes) holds three empty `recharts-wrapper`
  divs, 0 `<svg>`, 0 `recharts-surface`, 0 rectangle, 0 occurrence of the label text.
- Conclusion: Recharts 3 draws only after mounting in a browser. With it, the HTML smoke could assert the titles
  and the "see the data" tables but not a single chart element, the node component tests could not see the
  mirrored axis, and the page would show empty frames until JavaScript runs.

**The rules, each with the test that fails if broken.**

1. *No figure is computed or animated in the browser.* Every number, date and percentage the page shows is a
   field of the route's response, formatted only, and rendered at its final value: the dashboard uses no
   client component at all (no `Counter`). Tests: `web/tests/rassed-page.test.ts::test_page_imports_no_figure_helper_and_no_counter`,
   `::test_no_dashboard_component_is_a_client_component` (no `"use client"` in `components/rassed/*`),
   `web/tests/ledger.test.tsx::test_ledger_renders_final_server_values`, and each chart's
   `test_every_drawn_number_is_in_the_table` (rule 6).
2. *Expiry boundary.* A lot is expired when `as_of > j120` (`days_left < 0`); on J120 itself it is not expired
   and has `overrun_days == 0`. `overrun_days = -days_left` when `days_left < 0`, else 0. Tests:
   `test_dashboard_timeline.py::test_lot_on_j120_day_is_not_expired`,
   `::test_lot_one_day_past_j120_is_expired_with_overrun_1`.
3. *The band never depends on the filter, and the dashboard never fails because of one lot.* Risks are
   computed with `proc_or.contract.lot_risks_for(ids, ORSettings(), lots=all_lots)` (seed 42, 10 000 draws, the
   tender file's settings): its context, and so the duration samples, come from the whole portfolio, and draws are seeded per
   lot, so a lot's band is the same whatever else is selected. Only *eligible* lots are passed: selected, in a
   timeline status, with both `opening` and `j120`, not expired. Every other open-status lot is kept and carried
   with reason `missing_dates`; a lot whose simulation raises is kept with reason `simulation_failed`; both are
   listed in the timeline table and the watchlist ("risque non calculé") and counted in the summary. Tests:
   `test_dashboard_context.py::test_only_dated_lots_are_simulated`,
   `test_dashboard_timeline.py::test_band_is_the_same_with_and_without_filter`,
   `proc_or/tests/test_contract_lot_risks_for.py::test_one_failing_lot_does_not_fail_the_batch`,
   `app/tests/test_api_rassed_dashboard.py::test_lots_without_dates_do_not_break_the_route`.
4. *Simulated is labelled.* Every band, percentile and risk carries `label == "simulé"` and the page prints
   the simulated label (fr "simulé", ar "محاكاة") next to every band legend, in the table column headers, on the
   watchlist risk cell and in the snapshot line (date, seed, draws). Typical step ranges and plan gaps are
   observed and carry no such label. Tests: `test_dashboard_timeline.py::test_every_band_is_labelled_simulated`,
   `web/tests/offer-timeline.test.tsx::test_simulated_label_in_both_locales`, `web/tests/watchlist.test.tsx`.
5. *A heading never says something false.* Key selection is tested per edge case in Python (empty portfolio,
   undated-only, one lot, all expired, none expired with a failed simulation, restricted reader, step with no
   data, no signature dates, no selected lot with plan lines); the web test renders every key in both locales
   with the counts 0, 1, 2, 3, 11, 100 and asserts no `{` remains and the number is present.
6. *Every number drawn is in the table.* Each data label drawn in an SVG is a `<text class="datum">` with a
   `data-row` attribute naming its table row; axis tick labels are scale labels, not data, and carry
   `class="tick"`. For each chart, a test collects the datum texts and asserts each one appears in the cells of
   the table row it names; and the number of marks (bars, points, line vertices) equals the number of series
   values. Tests: `test_every_drawn_number_is_in_the_table` in `offer-timeline`, `signed-chart`,
   `durations-chart`, `plan-gap-chart` and `watchlist` tests.
7. *Mirroring.* In Arabic every horizontal axis runs right to left: an earlier date has a larger x; the dial
   arc runs counter-clockwise from the right. Tests: `web/tests/chart-scale.test.ts::test_rtl_earlier_date_is_to_the_right`,
   `::test_dial_arc_mirrors_in_rtl`, and each chart test asserts the direction in `ar`.
8. *The smoke does not weaken.* The marker element wraps the whole dashboard; the smoke keeps its two texts,
   adds the five chart titles and the simulated label, counts the rendered chart elements (SVG, bars, lines,
   text) inside each chart's testid within the marker, and checks two known synthetic numbers (21 lots in the
   ledger; 3 days of overrun on lot 108) in French and in Arabic, the Arabic one in the digits the Arabic locale
   uses (Western, `ar-TN`). PASS count 9 -> 11, web calls 3 -> 4. Test:
   `ops_tests/test_smoke.py::test_marker_inventory_counts_chart_elements_inside_the_marker_only`.
9. *Risk disclosure unchanged.* The route serves the band, percentiles, per-lot risk and the simulation snapshot
   only to `RISK_READERS = {procurement_officer, committee_secretariat, director_general}`, defined in the
   insights contract and kept equal to `app.access.PLANNING` (the policy of `GET /tenders/{n}/risk` today) by a
   test. Other readers get the same page with `risk_access = "restricted"`: no band, no percentile, no risk, no
   snapshot, and the simulation is not run; the page shows "réservé aux rôles de planification" where the band
   and the risk column would be, and no empty chart pretends to be data. Tests:
   `app/tests/test_api_rassed_dashboard.py::test_planning_user_sees_risk`,
   `::test_non_planning_reader_gets_no_risk_field`, `::test_risk_readers_equal_planning_policy`,
   `test_dashboard_context.py::test_restricted_load_does_not_simulate`.
10. *One rule for empty selections.* Lot-based parts (summary, timeline, watchlist, approved and signed lines,
    durations, plan gaps) use the selected lots only; the planned line uses the plan lines that pass the
    plan-line rule (Semantics). An empty selection therefore empties every lot-based part, and the planned line
    may still hold values; the signed heading then says so (`signed.noTrackedLots`). Tests:
    `test_dashboard_signed.py::test_empty_portfolio_and_empty_plan`,
    `::test_period_selecting_no_lot_keeps_planned_line`, and the same two through the route.
11. *Today is always on the timeline.* When the timeline has at least one dated row, its domain includes
    `today`. Test: `test_dashboard_timeline.py::test_future_only_openings_domain_starts_today`.
12. *One record's missing or partial data never fails the response.* It is kept, counted and shown with a
    reason. Every optional source field the builders read has a stated behaviour (Semantics, "Missing source
    fields") and its own test case; `test_every_optional_source_field_is_handled` walks the optional fields of
    `TenderLot`, `PlanItem`, `PlanMatch`, `StepGap` and `LotRisk` and fails if one is neither covered by a named
    case nor declared "not read". Route test: `test_partial_records_do_not_break_the_route`.

### The response contract (fixed here so Python and web build in parallel)

All dates are ISO `YYYY-MM-DD` strings, months `YYYY-MM`. Python models live in
`platform/modules/insights/contract.py`; the TypeScript mirror in `web/lib/rassed-dashboard.ts` uses the same
field names (snake_case). Fractions are rounded to 4 decimals by the server.

```text
DashboardFilters      start: str|None, end: str|None, zone: str|None, procedure: str|None, directorate: str|None
                      (zone/procedure/directorate: a value, or the sentinel "unset" meaning "field is empty")
Heading               key: HeadingKey, params: dict[str, int | str]
FilterOption          value: str, count: int                       # count over all lots, before filtering
DateSpan              start: date, end: date                       # inclusive, start <= end always
UndatedLot            lot_id, n, lot_index: int|None, reference: str|None, status,
                      reason: "missing_dates"
RiskStatus            "computed" | "expired" | "simulation_failed" | "restricted"

RassedDashboard
  as_of: date
  risk_access: "full" | "restricted"
  filters: AppliedFilters   = DashboardFilters + lots_total: int, lots_selected: int, undated_excluded: int
  options: FilterOptions    zones, procedures, directorates: list[FilterOption]  (sorted by value; "unset" last)
  summary: Summary          lots, in_progress, under_evaluation, alerts, urgent, j120_expired,
                            missing_dates: int, risk_not_computed: int|None   (None when restricted)
  timeline: OfferTimeline
  signed: SignedSeries
  durations: StepDurations
  plan_gaps: PlanGaps
  watchlist: Watchlist
  simulation: SimulationSnapshot|None   label="simulé", as_of: date, seed: int, n_runs: int,
                                        thin_steps: list[str], lots_simulated: int   (None when restricted)

OfferTimeline   rows: list[TimelineRow], undated: list[UndatedLot], today: date,
                domain_start: date|None, domain_end: date|None, heading: Heading
TimelineRow     lot_id, n, lot_index: int|None, reference: str|None, status, opening: date, j120: date,
                days_left: int, expired: bool, overrun_days: int, risk_status: RiskStatus,
                band: Band|None, risk: float|None, risk_display: str|None
Band            p10: date, p50: date, p90: date, before_j120: DateSpan|None, after_j120: DateSpan|None,
                label="simulé"

SignedSeries    months: list[MonthPoint], reference_month: str, consultations_excluded: int,
                plan_lines_without_month: int, plan_lines_unlinked_excluded: int,
                plan_lines_without_publish_month: int, approved_without_signature: int, heading: Heading
MonthPoint      month: str, planned: int, approved: int, signed: int,
                planned_cum: int, approved_cum: int, signed_cum: int

StepDurations   steps: list[StepDuration], anomalies: list[DurationAnomaly], thin_threshold: int, heading: Heading
StepDuration    step: str, cases: int, thin: bool, values: list[int], median: int|None,
                p25: int|None, p75: int|None, min: int|None, max: int|None
DurationAnomaly n: int, step: str, days: int

PlanGaps        default_step: "launch", steps: list[PlanGapStep]
PlanGapStep     step: "launch"|"open_offers"|"purchasing_commission"|"send_to_markets_commission",
                source: "tracking"|"plan_link", rows: list[PlanGapRow], missing_planned: int,
                missing_actual: int, overdue_not_started: int, heading: Heading
PlanGapRow      n: int, planned_month: str|None, actual_month: str|None, months_late: int|None,
                reason: "no_planned_month"|"not_started"|None    # a row with a reason has no bar

Watchlist       rows: list[WatchRow], undated: list[UndatedLot], total: int, shown: int, heading: Heading
WatchRow        lot_id, n, lot_index, reference, status, opening: date, j120: date, days_left: int,
                overrun_days: int, elapsed_days: int, window_days: int (121), dial_fraction: float (0..1),
                band: "safe"|"watch"|"critical"|"expired"|"unknown", milestones: list[DialMark],
                next_milestone: DialMark|None, risk_status: RiskStatus, risk: float|None,
                risk_display: str|None, risk_label: str|None
DialMark        key: "j60"|"j120_minus_45"|"j90"|"j120", date: date|None, fraction: float|None
                (both None when the lot's checkpoint is missing: drawn as "inconnu", never compared)
```

Every field of this contract whose value can be missing in the source is typed optional above; nothing else
is. The source fields the builders read, and what they do when one is null, are in "Missing source fields"
below.

`HeadingKey` and the params of each key (the closed list of 19; the web test reads it from `contract.py`):

| Key | Chosen when (first matching line wins) | Params |
| --- | --- | --- |
| `timeline.empty` | no dated row and no undated lot | none |
| `timeline.onlyUndated` | no dated row, undated lots exist | `undated` |
| `timeline.expired` | at least one expired row | `expired`, `total` |
| `timeline.atRisk` | full access, at least one band with `after_j120` | `atRisk`, `total` |
| `timeline.allWithin` | full access, every non-expired row has `risk_status == "computed"` and no `after_j120` | `total` |
| `timeline.noneExpired` | otherwise (restricted, or a failed simulation) | `total` |
| `signed.empty` | no month has planned, approved or signed > 0 | none |
| `signed.noTrackedLots` | no selected lot, planned > 0 somewhere | `plannedToDate`, `atMonth` |
| `signed.noSignatureDates` | approved_cum at the last month > 0 and signed_cum is 0 | `approved`, `plannedToDate`, `atMonth` |
| `signed.progress` | otherwise | `signed`, `plannedToDate`, `atMonth` |
| `durations.empty` | every step has 0 cases | none |
| `durations.allThin` | cases exist but every step is thin | `cases` |
| `durations.slowest` | at least one non-thin step: the one with the largest median (ties: earliest step) | `step`, `median`, `cases` |
| `planGap.empty` | the step has no row | `step` |
| `planGap.late` | at least one row with `months_late > 0` | `late`, `total`, `step` |
| `planGap.noneLate` | rows exist, none late | `total`, `step` |
| `watchlist.empty` | no dated row and no undated lot | none |
| `watchlist.onlyUndated` | no dated row, undated lots exist | `undated` |
| `watchlist.count` | dated rows exist | `total`, `shown`, `undated` |

`total` in timeline keys counts dated rows. `atMonth` is `reference_month` (below). Params named `*Month` or
`*Date` are ISO strings the web formats by locale; `step` is a step key the web translates; every other param is
an integer.

### Semantics, stated once

- **Lots on the dashboard**: every lot `list_tenders()` returns, then filters.
- **Filters** (all optional, combined with AND):
  - `zone`, `directorate`: exact match on the lot's field as `list_tenders` reports it (validated by a person,
    else proposed by code); `unset` matches lots whose field is empty.
  - `procedure`: exact match on `TenderLot.nature` (the only procedure field on a tracked lot); `unset` matches
    empty. The spec's filter name is kept on screen ("Procédure").
  - Period `start..end` (inclusive months): a lot is in the period when its launch month (month of
    `tuneps_insertion`, else `opening`, else `plan_month`) lies in it. With a bound set, lots without any of
    these dates are excluded and counted in `undated_excluded`. Without bounds, no lot is excluded.
  - Validation (route, 422): month format `^\d{4}-(0[1-9]|1[0-2])$`, `start <= end`, span at most 36 months,
    each string at most 100 characters. Unknown zone / directorate / procedure values are not errors: they
    select nothing.
  - Options are counted over all lots (before filtering), so the user can widen a filter.
- **Empty selections**: rule 10 above.
- **Summary** (the ledger, previously computed in TypeScript, same definitions): `lots` = selected lots;
  `in_progress` = lots not in `not_launched`, `signed`, `unsuccessful`; `under_evaluation` = status
  `under_evaluation`; `alerts` = `list_alerts(as_of)` entries of selected lots; `urgent` = those at level
  `escalation` or `overdue`; `j120_expired` = number of expired timeline rows (so the ledger and the timeline
  heading never disagree; test); `missing_dates` = number of undated lots; `risk_not_computed` = `missing_dates`
  plus rows with `risk_status == "simulation_failed"` (None when restricted).
- **Timeline universe**: selected lots with status in `published, opened, under_evaluation, evaluated,
  at_commission, approved_waiting_signature`. A lot of the universe with both `opening` and `j120` is a dated
  row; one missing either is an `UndatedLot` with reason `missing_dates` (fr "dates manquantes", ar "تواريخ
  ناقصة"). `days_left = (j120 - as_of).days`; `overrun_days` per rule 2.
- **Risk status of a dated row**: `expired` if expired (no simulation, no band, no risk); else `restricted` when
  the reader is not a risk reader; else `computed` with the band and risk from `lot_risks_for`, or
  `simulation_failed` when `lot_risks_for` lists the lot as failed or returns no percentile for it.
- **Band geometry** (server-computed, never inverted; `p10 <= p50 <= p90` as `proc_or` returns them):
  - fully before or on J120 (`p90 <= j120`): `before_j120 = [p10, p90]`, `after_j120 = None`;
  - straddling (`p10 <= j120 < p90`): `before_j120 = [p10, j120]`, `after_j120 = [j120 + 1 day, p90]`;
  - fully after (`p10 > j120`): `before_j120 = None`, `after_j120 = [p10, p90]`.
  A span `[a, b]` is drawn from `x(a)` to `x(b + 1 day)` (a day has width), so a one-day span has the width of
  one day and no span has a negative width.
- **Timeline order and domain**: expired rows first by `overrun_days` descending, then the others by `j120`
  ascending; ties by `lot_id`. Undated lots follow in the table, ordered by `lot_id`. With at least one dated
  row: `domain_start = min(today, earliest opening)`, `domain_end = max(today, every j120, every p90) + 1 day`;
  with none, both null and no chart is drawn (the heading and the undated list remain).
- **Signed series**: months = `start..end` if both set, else January..December of `as_of.year` (the spec's
  "sur 2026"). `planned`: plan lines with `kind == "tender"` (consultations counted in
  `consultations_excluded`) whose `planned["notify"]` falls on that month; lines with no notify month counted
  in `plan_lines_without_month`. Plan-line rule: when a period is set, a plan line counts only if its
  `planned["publish"]` month is in the period (the same "launched in the period" rule as lots; lines without a
  publish month are then counted in `plan_lines_without_publish_month`); when zone,
  procedure or directorate is set, a plan line counts only if it has a confirmed link to a selected tender, the
  others are counted in `plan_lines_unlinked_excluded`. `approved` / `signed`: per tender reference `n` (lots
  of one tender count once), the month of the earliest `board_date` / `signature_date` among its selected lots.
  Unit: plan line for planned, tender for actual (shown in the table caption). `approved_without_signature`:
  selected tenders with a board date and no signature date. Events outside the axis are not counted; cumulative
  values start at 0 on the first axis month. `reference_month` = the month of `as_of`, clamped to the axis; the
  heading's `plannedToDate` and `signed` are the cumulative values at that month.
- **Step durations**: `proc_or.contract.observed_step_durations(selected lots, as_of)` (new). **One sample (a
  "case") is one dated passage of a step by a tender**: lots of one tender that crossed the step on the same
  start and end dates count once; lots of one tender with different dates count separately, because they were
  processed separately (separate reports, sessions or board dates). This is exactly the sample the simulation
  draws from (`durations.py:34`), so the chart's thin flag and the simulation's `thin_steps` count the same
  thing. One entry per transition in `STEPS` order, entries with 0 cases kept. `thin = cases < thin_threshold`
  (5, from `proc_or`). When thin, `values` lists every observed duration and `median/p25/p75` are null (one
  point per case, as the spec says); when not thin, `values` is empty and `median, p25, p75` use
  `numpy.quantile(..., method="lower")`, so every shown value is an observed day count; `min`, `max` always when
  cases > 0. Negative durations are excluded and listed in `anomalies`.
- **Plan gaps**: one row per selected tender `n` of the step, always kept. Step `launch` (default, source
  `tracking`, no matching): planned month = month of the earliest `plan_month` among the tender's selected
  lots, actual = month of the earliest `tuneps_insertion` among them. Steps `open_offers`,
  `purchasing_commission`, `send_to_markets_commission` (source `plan_link`): tenders with a `match_plan()`
  entry whose `status == "confirmed"` and `plan_n` is set; planned month = `planned[step]` of the plan line
  (`PlanItem` with `kind == "tender"` and `n == plan_n`); the tracked date field is the entry's
  `StepGap.tracked_step` for that step (so the step mapping is not duplicated); actual = month of the earliest
  value of that field among the tender's **selected** lots only. `StepGap.planned`, `actual` and `months_late`
  are not read: they span every lot of the tender, including lots the filter excluded. `months_late = (actual
  year*12 + month) - (planned year*12 + month)` when both exist. A row without planned month has reason
  `no_planned_month` (counted in `missing_planned`); a row with a planned month and no actual has reason
  `not_started` (counted in `missing_actual`, and in `overdue_not_started` when the planned month is before
  `as_of`'s month); rows with a reason have no bar and show the reason in the table. Rows ordered by
  `months_late` descending, then rows with a reason, then `n`.
- **Watchlist**: the timeline's dated rows in the same order; `total` = dated rows, the first 12 shown, then the
  undated lots listed by name with "dates manquantes, risque non calculé". The window is the rules' J120
  window: J120 = opening + 121 days, so `window_days = 121` and `elapsed_days = (as_of - opening).days`;
  `dial_fraction = round(min(max(elapsed_days / 121, 0), 1), 4)` (day 60 -> 0.4959, day 120 -> 0.9917, day 121
  = the J120 day -> 1.0); `milestones` from the lot's `j60`, `j120_minus_45`, `j90`, `j120` dates with fraction
  = days from opening / 121 (0.5041, 0.6281, 0.7521, 1.0), and date and fraction null for a missing checkpoint.
  `band`, first matching line: `expired` if expired; `critical` if J90 is known and `as_of >= j90`; `watch` if
  J60 is known, `as_of >= j60` and J90 is known (not reached); `safe` if J60 is known and `as_of < j60`;
  otherwise `unknown` (a checkpoint needed to decide is missing). `next_milestone` = the first known milestone
  with date `>= as_of`.
- **Missing source fields** (rule 12; every optional field of the source models, and what the builders do):

  | Source field | When null |
  | --- | --- |
  | `TenderLot.lot_index`, `reference` | shown as the tender number alone / "—" |
  | `TenderLot.nature`, `zone`, `directorate` | matched by the `unset` filter value, counted under `unset` |
  | `TenderLot.plan_month`, `tuneps_insertion`, `opening` | launch-month fallback; none of the three: `undated_excluded` when a period is set |
  | `TenderLot.opening`, `j120` | lot of the timeline universe becomes an `UndatedLot` (`missing_dates`) |
  | `TenderLot.j60`, `j90`, `j120_minus_45` | checkpoint drawn as unknown; band per the rule above |
  | `TenderLot.sent_for_evaluation`, `evaluation_report`, `commission_submission` | no duration case for the transitions it bounds; plan-gap actual from the other selected lots, else `not_started` |
  | `TenderLot.board_date`, `signature_date` | not counted in approved / signed; `approved_without_signature` when only the signature is missing |
  | `PlanItem.planned[k]` (absent or null) | `notify`: `plan_lines_without_month`; `publish` with a period set: `plan_lines_without_publish_month`; a plan-gap step: `no_planned_month` |
  | `PlanMatch.plan_n` | a confirmed entry without it is treated as unlinked |
  | `StepGap.tracked_step` (or no `StepGap` for the step) | no tracked date to compare: row kept with reason `not_started`, counted in `missing_actual` (the three linked steps always have one in `plan_matching.py:19-24`, so this is a data error, not a normal case) |
  | `LotRisk.risk` | `risk` and `risk_display` null, shown "—" |
  | `LotRisk.signature_p10`, `p50`, `p90` | any null: `risk_status = "simulation_failed"`, no band |
  | `LotRisk.j120`, `days_left` | not read (taken from `TenderLot`) |

  Fields not read by any builder are listed as such in the coverage test (for example `object`, `awardee`,
  `amount_tnd`, `StepGap.planned`, `StepGap.actual`, `StepGap.months_late`, `LotRisk.current_step`).

### Rejected

- Recharts: probed, renders no SVG on the server (evidence above).
- Rendering headings as full sentences in Python: the catalogue is the single home of words (and the i18n
  parity test guards it); the server still chooses the sentence and every number.
- Guarding `proc_or/risk.py` itself: the decision-maker asked not to change the risk code unless it is the only
  clean place. It is not: the loader passes only dated lots, and the new batch function isolates any other
  per-lot failure without touching `lot_risk`.
- Redefining a duration case as "one per tender": it would make the chart disagree with the simulation's own
  thin-step flags and hide lots processed on different dates.
- A cache of simulation results: one run per request on the eligible lots is bounded (performance test) and a
  cache would need a data fingerprint and invalidation on import; not worth it for phase 1.

## Work units

Every unit: no package install, no virtual environment, no service start. Python checks run from `platform/`
in the environment the dispatcher provides; web checks run in the dispatcher's copy of `web/`. Do not write an
issue number in code or comments. Every file list is exhaustive.

### U1: insights contract

- **Module:** `platform/modules/insights`
- **Depends on:** none
- **Files:** `platform/modules/insights/contract.py`, `platform/modules/insights/service.py`,
  `platform/modules/insights/tests/test_contract.py`
- **Change:** delete `WatchlistItem`, `PortfolioStatus`, `StepBottleneck`, `PlanGap` and the four stub functions;
  add every model of the response contract, `HeadingKey` as a `Literal` of the 19 keys, `RiskStatus`,
  `RISK_READERS: frozenset[Role] = frozenset({"procurement_officer", "committee_secretariat", "director_general"})`
  (import `Role` from `modules.identity.contract`), and these functions, each lazily importing its implementation
  (the pattern of the existing contract): `rassed_dashboard(filters: DashboardFilters, include_risk: bool) ->
  RassedDashboard` (in `dashboard.py`, U3); `portfolio_status(filters, include_risk=False) -> Summary`,
  `offer_timeline(filters, include_risk=False) -> OfferTimeline`, `expiry_watchlist(filters, include_risk=False)
  -> Watchlist` (U4's `dashboard_timeline.py`); `signed_plan_vs_reality(filters) -> SignedSeries`,
  `bottlenecks(filters) -> StepDurations`, `plan_vs_reality(filters) -> PlanGaps` (U5's `dashboard_plan.py`).
  Each single-chart function is `build_x(load_context(filters, include_risk=...))`. `PLANNED` becomes empty and
  `health()` reports the module like a built module (follow another built module's `health`). Remove the four
  stubs and `_planned` from `service.py`.
- **Tests:** `tests/test_contract.py`: health no longer a stub; the 19 keys are exactly the table's;
  `RISK_READERS` holds exactly the three planning roles; the stub test goes.
- **Done when:** `cd platform && lint-imports && pytest modules/insights -rs` green.

### U2: proc_or exposes step durations and a failure-isolating risk batch

- **Module:** `platform/modules/proc_or`
- **Depends on:** none
- **Files:** `platform/modules/proc_or/contract.py`, `platform/modules/proc_or/service.py`,
  `platform/modules/proc_or/tests/test_contract_step_durations.py` (new),
  `platform/modules/proc_or/tests/test_contract_lot_risks_for.py` (new)
- **Change:**
  - `StepDurationSamples(step: str, days: list[int])`, `ObservedStepDurations(steps: list[StepDurationSamples],
    anomalies: list[DataAnomaly], thin_threshold: int)` and `observed_step_durations(lots: list[TenderLot],
    as_of: date | None = None) -> ObservedStepDurations`, a thin wrapper over `durations.observed_durations` and
    `THIN_SAMPLES`: one entry per transition in order (target step names), sorted ascending, empty lists kept.
    `durations.py` is unchanged.
  - `LotRiskFailure(lot_id: str, error: str)` (the exception class name only, never its message or data),
    `LotRiskBatch(risks: list[LotRisk], failed: list[LotRiskFailure], run_info: RunInfo)` and
    `lot_risks_for(lot_ids: list[str], settings: ORSettings | None = None, lots: list[TenderLot] | None = None,
    as_of: date | None = None) -> LotRiskBatch`. In `service.py`: build the context once with
    `build_context(s, lots=lots, as_of=as_of)` (the whole
    portfolio: the caller passes every lot it loaded, so the duration samples are those of `open_lot_risks`;
    `None` reads the repository as `open_lot_risks` does), then for each requested id in the given order call
    `lot_risk(...)` for that lot inside `try/except Exception`, logging the lot id and the exception class and
    recording a `LotRiskFailure`; an id not in the portfolio is recorded with `error="not_found"`. `risk.py`, `simulate.py`, `open_lot_risks` and `_risks` are unchanged.
- **Tests:** durations: empty lots -> six steps, all empty, no anomaly; two lots of one tender with the same two
  dates count once; `test_five_differently_dated_lots_of_one_tender_are_five_cases` (and therefore not thin);
  a negative duration is excluded and listed with its `n` and step; `as_of` hides a transition ending after it; a
  transition ending on `as_of` is kept; `thin_threshold == 5`. Risk batch (portfolios passed through `lots=`, built with
  `proc_or/tests/helpers.py` `lot(...)`; no other module's test code imported): `test_one_failing_lot_does_not_fail_the_batch` (monkeypatch the service's
  `lot_risk` to raise for one id: the others are returned, the failure is recorded with the class name);
  `test_unknown_id_is_reported_not_found`; `test_empty_ids_returns_run_info`;
  `test_requesting_only_dated_lots_ignores_undated_ones` (a portfolio holding a published lot with no opening and
  an open lot with no dates: requesting the dated ids succeeds); `test_batch_matches_open_lot_risks_for_same_lot`
  (same percentiles as `open_lot_risks` for a dated open lot on a clean portfolio).
- **Done when:** `cd platform && lint-imports && pytest modules/proc_or -rs` green.

### U3: insights filters, context loader and aggregate

- **Module:** `platform/modules/insights`
- **Depends on:** U1, U2
- **Files:** `platform/modules/insights/dashboard_context.py` (new), `platform/modules/insights/dashboard.py`
  (new), `platform/modules/insights/tests/dashboard_helpers.py` (new),
  `platform/modules/insights/tests/test_dashboard_context.py` (new)
- **Change:**
  - `dashboard_context.py`: `DashboardContext` (frozen dataclass): `as_of`, `filters`, `include_risk`,
    `all_lots`, `lots` (selected), `undated_excluded`, `plan`, `matches: PlanMatchReport`, `alerts`,
    `risks: dict[str, LotRisk]`, `risk_failures: dict[str, str]`, `run_info: RunInfo | None`,
    `settings: ORSettings`. `parse_month`, `validate_filters(filters)` raising `ValueError` with a French message
    (the route turns it into 422), `launch_month(lot)`, `select_lots(lots, filters) -> (selected,
    undated_excluded)`, `filter_options(lots) -> FilterOptions`, `TIMELINE_STATUSES`, `is_dated(lot)`
    (`opening` and `j120` both set), `eligible_for_risk(lot, as_of)` (timeline status, dated, not expired), and
    `load_context(filters, include_risk, as_of=None)` which calls `proc_contracts.contract.list_tenders()`,
    `list_plan()`, `match_plan()`, `list_alerts(as_of=as_of)` once each and, only when `include_risk`,
    `proc_or.contract.lot_risks_for([eligible selected ids], ORSettings(), lots=all_lots, as_of=as_of)` once (the same `as_of`
    as every other part); `as_of` defaults to
    `kernel.config.get_settings().today()`.
  - `dashboard.py`: `rassed_dashboard(filters, include_risk)`: validate, `load_context` once, call the six
    builders (U4: `build_summary`, `build_timeline`, `build_watchlist`; U5: `build_signed`, `build_durations`,
    `build_plan_gaps`), each `(ctx) -> model`, imported inside the function; assemble `risk_access`,
    `AppliedFilters`, `FilterOptions`, and `SimulationSnapshot` (None unless `include_risk`; from `ctx.settings`,
    `ctx.run_info.thin_steps` and the number of lots simulated).
  - `tests/dashboard_helpers.py`: `AS_OF = date(2026, 11, 27)`, `lot(n, status, lot_index=None, zone=None,
    directorate=None, nature=None, **step_day_offsets) -> TenderLot` (J milestones derived from opening + 61 / 76
    / 91 / 121, none without opening; `blank=("j60", ...)` sets the named fields to None after derivation, for
    every optional `TenderLot` field), `risk(lot, p10, p50, p90, blank=())` -> `LotRisk`,
    `plan_item(n, kind="tender", **planned_months)` (a step left out is absent; `step=None` is null),
    `match(n, plan_n, status="confirmed", steps=...)` -> `PlanMatch`,
    `context(lots, plan=(), matches=None, alerts=(), risks=None, failures=None, filters=None, include_risk=True,
    as_of=AS_OF)` building a `DashboardContext` without I/O (selection via `select_lots`). Do not import
    `proc_contracts.tests` (import-linter forbids it).
- **Tests:** month format, `start > end`, 37 months rejected; 36 accepted; each filter alone and combined;
  `unset` matches empty fields; unknown value selects nothing; launch-month fallback order; undated lots kept
  without bounds and counted when a bound is set; boundary months inclusive; options counted before filtering
  with `unset` last; `test_loader_calls_each_source_once` (monkeypatch the contract functions with counters);
  `test_only_dated_lots_are_simulated` (an undated open lot, an expired lot and an unselected lot are not in the
  ids passed); `test_restricted_load_does_not_simulate`.
- **Done when:** `cd platform && lint-imports && pytest modules/insights -rs` green.

### U4: timeline, watchlist and summary builders

- **Module:** `platform/modules/insights`
- **Depends on:** U1, U3
- **Files:** `platform/modules/insights/dashboard_timeline.py` (new),
  `platform/modules/insights/tests/test_dashboard_timeline.py` (new),
  `platform/modules/insights/tests/test_dashboard_watchlist.py` (new)
- **Change:** `build_summary(ctx) -> Summary`, `build_timeline(ctx) -> OfferTimeline`,
  `build_watchlist(ctx) -> Watchlist`, exactly as the Semantics section says, including heading key choice.
- **Tests (`dashboard_helpers.context`):** empty portfolio (`timeline.empty`, `watchlist.empty`, summary all 0,
  domain null); undated only (`timeline.onlyUndated`, `watchlist.onlyUndated`, `missing_dates` counted, no row);
  one lot; `test_lot_on_j120_day_is_not_expired`; `test_lot_one_day_past_j120_is_expired_with_overrun_1`;
  expired rows first ordered by overrun then by J120; an expired lot has `risk_status == "expired"` and no band;
  `test_band_fully_before_j120` (p90 == j120: before = [p10, j120], after None);
  `test_band_straddling_j120` (p90 = j120 + 1: before = [p10, j120], after = [j120 + 1, j120 + 1]);
  `test_band_fully_after_j120` (p10 = j120 + 3: before None, after = [p10, p90]);
  `test_band_spans_are_never_inverted` (property over a grid of p10/p90/j120 offsets);
  `test_future_only_openings_domain_starts_today`; domain end is one day past the latest of today, J120 and p90;
  `test_failed_simulation_is_kept_and_counted` (risk_status `simulation_failed`, heading `noneExpired`, counted in
  `risk_not_computed`); `test_restricted_rows_have_no_band_or_risk` (and heading never `atRisk` or
  `allWithin`); `test_band_is_the_same_with_and_without_filter`; `test_every_band_is_labelled_simulated`;
  heading keys `expired`, `atRisk`, `allWithin` with their params; `j120_expired` equals the expired row count;
  urgent counts escalation and overdue only; alerts of unselected lots not counted. Watchlist:
  `test_dial_fraction_on_stated_days` (day 0 -> 0.0, day 60 -> 0.4959, day 120 -> 0.9917, day 121 -> 1.0,
  day 130 -> 1.0); milestone fractions 0.5041, 0.6281, 0.7521, 1.0; band thresholds on the J60 and J90 days
  themselves; next milestone on its own day; 13 dated rows -> `total 13, shown 12`; undated lots listed after,
  with reason; risk label "simulé" when computed, null when restricted;
  `test_missing_checkpoints_are_unknown_not_a_crash` (opening and J120 set, `blank=("j60", "j90",
  "j120_minus_45")`: row kept, those marks with null date and fraction, `band == "unknown"`, next milestone J120;
  and J60 alone missing before J90: `band == "unknown"`; J90 alone missing after J60: `band == "unknown"`).
- **Done when:** `cd platform && pytest modules/insights -rs` green.

### U5: signed, durations and plan-gap builders

- **Module:** `platform/modules/insights`
- **Depends on:** U1, U2, U3
- **Files:** `platform/modules/insights/dashboard_plan.py` (new),
  `platform/modules/insights/tests/test_dashboard_signed.py` (new),
  `platform/modules/insights/tests/test_dashboard_durations.py` (new),
  `platform/modules/insights/tests/test_dashboard_plan_gaps.py` (new)
- **Change:** `build_signed(ctx) -> SignedSeries`, `build_durations(ctx) -> StepDurations` (calls
  `proc_or.contract.observed_step_durations(ctx.lots, ctx.as_of)`), `build_plan_gaps(ctx) -> PlanGaps`, exactly
  as the Semantics section says.
- **Tests:** signed: `test_empty_portfolio_and_empty_plan` (12 months of zeros, `signed.empty`);
  `test_period_selecting_no_lot_keeps_planned_line` (plan lines published in the period, no lot launched in it:
  approved and signed all 0, planned > 0, heading `signed.noTrackedLots`); consultations excluded and counted;
  plan line without notify month counted; two lots of one tender counted once; earliest board date wins; event in
  December of the previous year not counted; cumulative monotone and equal to the running sum; approvals with no
  signature date -> `signed.noSignatureDates`; `approved_without_signature`; zone filter drops unlinked plan lines
  and counts them; `reference_month` clamped when `as_of` is before or after the axis. Durations: empty -> six
  steps with 0 cases, `durations.empty`; 4 cases -> thin, values listed, no median; 5 cases -> range with
  `method="lower"` (exact values on a fixed set); `test_five_differently_dated_lots_of_one_tender_make_a_range`
  (5 cases, not thin); five lots of one tender with identical dates -> 1 case, thin; negative excluded and in
  anomalies; all thin -> `durations.allThin`; slowest tie broken by step order. Plan gaps: launch month gap
  positive when late, zero on the same month, negative when early, across a year boundary; missing plan_month
  counted; overdue not started counted on the boundary month (planned month == as_of month is not overdue); only
  confirmed links used for the three linked steps (proposed and unmatched ignored); no confirmed link ->
  `planGap.empty`; ordering; empty selection -> every step empty;
  `test_linked_gap_uses_selected_lots_only` (the reviewers' case: one tender, two lots; lot A launched and opened
  in February, lot B launched in June and opened in July; plan line with `open_offers` in June; period June..June
  selects lot B only: the `open_offers` row has actual July and `months_late == 1`, not February and -4, even
  though the tender's `StepGap` says February); `test_linked_step_without_planned_month_is_kept` (confirmed link,
  plan line with `open_offers=None`: row kept with `planned_month None`, reason `no_planned_month`, counted, no
  error); `test_launch_without_plan_month_is_kept` (same for `launch`); `test_not_started_row_has_reason`;
  `test_plan_line_without_publish_month_with_period_is_counted`.
- **Done when:** `cd platform && pytest modules/insights -rs` green.

### U6: the route, its access policy and its API tests

- **Module:** `platform/modules/insights/adapters`, `platform/app`
- **Depends on:** U4, U5
- **Files:** `platform/modules/insights/adapters/__init__.py` (new, empty),
  `platform/modules/insights/adapters/http.py` (new), `platform/app/api.py`, `platform/app/access.py`,
  `platform/app/tests/test_access.py`, `platform/app/tests/test_api_rassed_dashboard.py` (new).
  Six files, kept together on purpose: four are one-line edits (empty package file, one `include_router`
  entry, one `POLICY` entry, one `LITERAL_MATRIX` entry with `+ 1`), and splitting them would leave a route
  without its policy between two waves.
- **Change:** `router = APIRouter(tags=["insights"])`, `GET /dashboard/rassed` with query parameters `start`,
  `end`, `zone`, `procedure`, `directorate` (each `str | None`, max length 100), returning `RassedDashboard`;
  `include_risk = has_any_role(request.state.user, RISK_READERS)` (`modules.identity.contract.has_any_role`);
  `ValueError` from validation -> 422 with the message. Import only `modules.insights.contract` and
  `modules.identity.contract`. Add the router to the `include_router` loop in `api.py`. In `access.py`,
  `("GET", "/dashboard/rassed"): READ_TENDERS`. In `test_access.py`, add the same entry to `LITERAL_MATRIX` with
  `_READ` spelled out and add `+ 1` to the sum at `:228` with a comment naming the dashboard (the hand count stays:
  it is the guard against a silent route; confirmed by the decision-maker).
- **Tests (`signed_in_client(app, monkeypatch, roles)`, synthetic set, `AS_OF` 2026-11-27):**
  `test_planning_user_sees_risk` (procurement_officer: 200, `risk_access == "full"`, `summary.lots == 21`, lot
  `107` dated with `days_left == 0` and not expired, lot `108` expired with `overrun_days == 3` and no band,
  every band labelled "simulé", `simulation.seed == 42`, `simulation.n_runs == 10000`, `j120_expired` equals the
  expired row count); `test_non_planning_reader_gets_no_risk_field` (evaluation_member: 200, `risk_access ==
  "restricted"`, `simulation is None`, every row `band is None` and `risk is None`, no key `signature_p10`,
  `signature_p50`, `signature_p90` anywhere in the JSON, the same lots and dates as the planning user);
  `test_risk_readers_equal_planning_policy` (`RISK_READERS == app.access.PLANNING`);
  `test_lots_without_dates_do_not_break_the_route` (an `InMemoryRepository` portfolio, pattern of
  `app/tests/test_insights_wiring.py:22-24`, holding two dated open lots, an expired lot, a published lot with no
  opening and no J120, and an under-evaluation lot with no dates: 200 for a planning user; the dated lots have
  their bands; the expired lot its overrun; the two undated lots in `timeline.undated` and `watchlist.undated`
  with reason `missing_dates`; `summary.missing_dates == 2` and `risk_not_computed == 2`);
  `test_response_carries_no_confidential_field` (no key named `amount_tnd`, `awardee`, `object`,
  `estimated_cost_kdt`, `amount` anywhere); `test_empty_portfolio_through_the_route` (an empty
  `InMemoryRepository` and an empty plan: 200, every series empty with its empty heading);
  `test_period_with_no_lot_keeps_planned_line_through_the_route` (its own fixture, not the synthetic set: an
  `InMemoryRepository` with two lots launched (TUNEPS insertion) in 2026-03 and one tender plan line with
  `publish` and `notify` both 2026-06 (served by monkeypatching `proc_contracts.contract.list_plan` and
  `match_plan` if the repository does not hold plan lines); request `start=2026-06&end=2026-06`, `AS_OF`
  2026-11-27: no lot selected, every lot-based part empty, `signed.months` = `[2026-06]` with `planned == 1`,
  `reference_month == "2026-06"`, heading `signed.noTrackedLots` with `plannedToDate == 1`);
  `test_partial_records_do_not_break_the_route` (an in-memory portfolio where one dated open lot has no J60, J90
  or J120-45, one tender has no `plan_month`, one confirmed link points to a plan line with `open_offers=None`,
  and one lot lacks `nature`, `zone`, `board_date`: 200, each record present with its reason or unknown mark); `start=2026-13` -> 422, `start > end` -> 422;
  `procedure=unset` returns the lots whose nature is empty; `legal_admin` -> 403, no session -> 401 (also covered
  by the matrix); the band of a lot is identical with and without `zone=unset`;
  `test_dashboard_on_300_lots_is_fast` (300 dated open lots in an `InMemoryRepository`, one call under 20 s on
  CI, guarding against a quadratic build).
- **Done when:** `cd platform && lint-imports && pytest app modules/insights -rs` green, then the full `pytest -rs`.

### U7: web types, query and formatters

- **Module:** `web/`
- **Depends on:** none (the contract is fixed in this plan)
- **Files:** `web/lib/rassed-dashboard.ts` (new), `web/lib/format.ts` (new),
  `web/tests/rassed-dashboard.test.ts` (new), `web/tests/format.test.ts` (new)
- **Change:**
  - `rassed-dashboard.ts`: TypeScript types mirroring the contract (`HEADING_KEYS` as a `const` array of the 19
    keys); `parseDashboardQuery(searchParams) -> { query: URLSearchParams; step: PlanGapStepKey; invalid: string[] }`
    (same month regex and 36-month rule as the server; invalid values dropped and reported, never sent);
    `dashboardHref(locale, current, changes)` keeping the other parameters; `headingValues(heading, locale, tStep)`
    turning `*Month` / `*Date` params into formatted strings and `step` into its translated label; integers are
    passed through **unformatted** (numbers, not strings), so ICU selects the plural on the number and formats
    it in the locale itself (formatting first breaks counts of 1000 and more: French `1 000` reads as NaN,
    Arabic `1.000` as 1).
  - `format.ts`: `intlLocale(locale)` (`ar` -> `ar-TN`, `fr` -> `fr-TN`), `formatDate`, `formatMonth`,
    `formatNumber`, `formatPercent`, all with `timeZone: "UTC"` for date-only values (so a negative offset never
    shifts a day). Arabic digits stay as ICU gives them for `ar-TN` (Western).
- **Tests:** query parsing (valid, invalid month, inverted range, 37 months, unknown step falls back to
  `launch`, `unset` kept); href keeps filters and replaces one key; `test_heading_counts_stay_numbers`
  (`headingValues` returns `typeof === "number"` for every integer param); dates formatted in both locales, `2026-03-01`
  stays 1 March whatever the process time zone (explicit `timeZone`); `test_arabic_digits_are_western`
  (documents the current decision, and is the decision the smoke relies on); heading values formatted.
- **Done when:** `npm run typecheck && npm test` green in the dispatcher's copy of `web/`.

### U8: chart and dial geometry

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/lib/chart-scale.ts` (new), `web/tests/chart-scale.test.ts` (new)
- **Change:** `dayScale(domainStart, domainEnd, x0, x1, dir)` and `linearScale(min, max, x0, x1, dir)` returning
  `x(value)` (in `rtl` the range is reversed); `spanRect(span, scale)` returning `{x, width}` from `x(start)` to
  `x(end + 1 day)` with `width >= 0` always (min 1 px for a one-day span); `monthTicks(start, end)`, `niceMax(n)`,
  `textAnchor(dir, logical: "start"|"end")`; `dialArc(fraction, dir, cx, cy, r)` returning the SVG path of a
  half-circle arc that starts on the reading-start side (left in `ltr`, right in `rtl`) and `dialPoint(fraction,
  dir, ...)` for milestone ticks.
- **Tests:** `test_rtl_earlier_date_is_to_the_right`; ltr the reverse; single-day domain does not divide by
  zero; `spanRect` never negative and one day wide for a one-day span; `test_dial_arc_mirrors_in_rtl` (for
  fraction 0.4959 the `rtl` end point is the mirror of the `ltr` one about `cx`); dial points for 0.4959 and
  0.9917 differ from those for 0.5 and 1.0 (a 120-day denominator would be visible).
- **Done when:** `npm run typecheck && npm test` green.

### U9: catalogues and the heading test

- **Module:** `web/`
- **Depends on:** U1 (the test reads `HeadingKey` from `contract.py`), U7 (`HEADING_KEYS`)
- **Files:** `web/messages/fr.json`, `web/messages/ar.json`, `web/tests/dashboard-messages.test.ts` (new)
- **Change:** new namespace `charts` in both catalogues (keep every existing key, including `dashboard.inProgress`
  and `dashboard.ofTotal`, which the smoke reads): `charts.simulated` (fr "simulé", ar "محاكاة"),
  `charts.observed`, `charts.restricted` (fr "Réservé aux rôles de planification", with an Arabic equivalent),
  `charts.riskNotComputed`, `charts.reasons.missing_dates` (fr "dates manquantes", ar "تواريخ ناقصة"),
  `charts.reasons.simulation_failed`, `charts.reasons.no_planned_month`, `charts.reasons.not_started`,
  `charts.unknown` (a missing checkpoint or band), `charts.seeData`, `charts.snapshot` (`{date}`, `{seed}`, `{draws}`),
  `charts.filters.*` (title, period, start, end, zone, procedure, directorate, all, unset, apply, reset, invalid,
  selected `{selected}` / `{total}`, undated `{count}`), `charts.procedure.{ordinary,simplified,framework}`,
  `charts.steps.*` (the six duration steps and the four plan-gap steps), `charts.timeline.*` (title, today,
  opening, j120, band, bandAfter, overrun `{days}`, expiredTag, undatedTitle, columns: lot, opening, j120,
  daysLeft, overrunDays, p10, p50, p90, risk, reason), `charts.signed.*` (title, planned, approved, signed,
  unitNote, consultationsExcluded `{count}`, withoutMonth `{count}`, unlinkedExcluded `{count}`,
  approvedWithoutSignature `{count}`, columns), `charts.durations.*` (title, cases `{count}`, range, anomalies,
  columns), `charts.planGap.*` (title, stepSelector, late, early, onTime, missingPlanned `{count}`,
  overdueNotStarted `{count}`, columns), `charts.watchlist.*` (title, daysLeft `{days}`, overdueBy `{days}`,
  dialLabel, bands, undatedTitle, columns), `charts.ledger.*` if the ledger needs new labels, and
  `charts.headings.<key>` for the 19 keys, with ICU `plural` on every count (Arabic: `zero`, `one`, `two`, `few`,
  `many`, `other`). Exact wording is the implementer's, in French and Arabic. The timeline table caption states
  the relation "dépassement = jours après le J120 ; jours restants = jours avant le J120 ; l'un des deux est
  toujours nul".
- **Tests:** `dashboard-messages.test.ts` reads the `HeadingKey` literal from
  `platform/modules/insights/contract.py` (pattern of `tests/rule-facts.test.ts`), asserts it equals
  `HEADING_KEYS`, that every key has `charts.headings.<key>` in both catalogues whose placeholders are exactly
  the table's params, and that rendering each key with `createTranslator` from `next-intl` leaves no `{`.
  `test_plural_category_and_digits` for every key with a count, counts 0, 1, 2, 3, 11, 100, 101, 1000, 1234, in
  both locales, with raw numbers: (a) the output contains `new Intl.NumberFormat(intlLocale(locale)).format(n)`
  (the rendered digits); (b) the plural branch is right: the output with that number replaced by `#` equals the
  output for the reference number of the same `Intl.PluralRules(intlLocale(locale)).select(n)` category
  (zero 0, one 1, two 2, few 3, many 11, other 100) with its number replaced the same way. `i18n.test.ts` keeps
  passing.
- **Done when:** `npm run typecheck && npm test` green.

### U10: data table and component test setup

- **Module:** `web/`
- **Depends on:** none
- **Files:** `web/vitest.config.ts`, `web/components/rassed/data-table.tsx` (new), `web/tests/data-table.test.tsx` (new)
- **Change:** `vitest.config.ts`: include `tests/**/*.test.{ts,tsx}`; nothing else changes.
  `components/rassed/data-table.tsx` (server component): `DataTable({ id, summary, caption, columns, rows })`
  rendering `<details>` / `<summary>` (native keyboard access) and a `<table>` with `<caption>`,
  `<th scope="col">`, rows given as `{ key, cells: string[] }` (already formatted) with `data-row={key}` on each
  `<tr>`. The same file exports `rowCellsFromHtml(html, rowKey): string[]` and `datumTexts(html):
  { row: string; text: string }[]` (small string parsers used only by tests), so every chart test shares one
  parser for rule 6.
- **Tests:** `renderToStaticMarkup` gives a `details` with a `summary`, a caption, one `tr` per row with its
  `data-row`, header cells with `scope="col"`; `rowCellsFromHtml` returns the cells of the named row;
  `datumTexts` finds `text.datum` elements and ignores `text.tick`.
- **Done when:** `npm run typecheck && npm test` green.

### U11: offer-validity timeline component

- **Module:** `web/`
- **Depends on:** U7, U8, U9, U10
- **Files:** `web/components/rassed/offer-timeline.tsx`, `web/components/rassed/offer-timeline.css`,
  `web/tests/offer-timeline.test.tsx` (all new)
- **Change:** server component `{ series, simulation, riskAccess, locale, t }` (`t` a next-intl translator for
  `charts`). `<figure data-testid="chart-timeline">`, `<figcaption>` = heading; SVG `role="img"` with
  `aria-labelledby` and a `<desc>`; when `rows` is empty no SVG is drawn. One row per dated row: a `<rect>` bar
  opening -> J120; when `band` is present, its `before_j120` span as a neutral `<rect>` and its `after_j120` span
  as an orange-red (`--boundary`) hatched `<rect>`, both through `spanRect`, plus a p50 tick; expired rows: bar to
  J120 then an orange-red overrun `<rect>` J120 -> today with `<text class="datum" data-row={lot_id}
  data-testid={"overrun-" + lot_id}>+{overrun_days} j</text>` (status never by colour alone); the "today" line;
  month ticks as `<text class="tick">`; all x through `dayScale(..., dir)`; text anchors through `textAnchor`.
  Legend with the simulated label when `riskAccess == "full"`, else the restricted notice in its place. Rows
  container scrolls past a fixed height. `DataTable` rows keyed by `lot_id`, columns lot, opening, J120, days left
  (`days_left` when >= 0, else "—"), overrun days (`overrun_days` when > 0, else "—"), p10, p50, p90 (headers
  suffixed with the simulated label) and risk when full access, and the reason for undated lots (listed after the
  dated rows, "dates manquantes, risque non calculé") and for `simulation_failed` rows. Snapshot line from
  `simulation` when present.
- **Tests (`renderToStaticMarkup`, real catalogues):** empty series renders the empty heading and no SVG;
  undated-only renders the heading and the undated list; bar count == dated rows; table rows == dated rows +
  undated lots; `test_every_drawn_number_is_in_the_table`; expired row has the overrun datum and no band;
  `test_band_segments_in_three_cases` (fully before: one neutral rect; straddling: neutral and orange-red rects
  meeting at the J120 day boundary; fully after: one orange-red rect; all widths >= 0); in `ar`, the overrun rect
  lies to the left of the J120 x; in `fr`, to the right; `test_simulated_label_in_both_locales`; restricted:
  no band rect, the restricted notice present, no p10/p50/p90/risk column; today line within the SVG width when
  every opening is in the future.
- **Done when:** `npm run typecheck && npm test` green.

### U12: watchlist component with the 120-day dial

- **Module:** `web/`
- **Depends on:** U7, U8, U9, U10
- **Files:** `web/components/rassed/watchlist.tsx`, `web/components/rassed/watchlist.css`,
  `web/tests/watchlist.test.tsx` (all new)
- **Change:** `<section data-testid="watchlist">`, heading, one `li` per shown row with a 44 px SVG dial
  (`dialArc(dial_fraction, dir)`, ticks at `milestones[].fraction` through `dialPoint`, `aria-label` with days
  left or overdue days), band as text and class, next milestone date, days left or overrun as
  `<text class="datum">` / text cell, risk with simulated label when computed, "risque non calculé" with the
  reason otherwise, the restricted notice when restricted; then the undated lots with their reason; footer
  "{shown} / {total}"; a `DataTable` with the same rows.
  A milestone with null fraction gets no tick and is listed as "inconnu" in the row; band `unknown` is shown as
  text, never as a colour alone.
- **Tests:** `test_unknown_checkpoint_has_no_tick_and_a_label`; `test_dial_arc_for_stated_fractions` (0.4959 and 0.9917 give the arcs `dialArc` computes, distinct
  from full); `test_dial_mirrors_in_arabic`; 12 rows shown of 13; undated lots listed with their reason;
  `test_every_drawn_number_is_in_the_table`; restricted rows show no risk.
- **Done when:** `npm run typecheck && npm test` green.

### U13: signed plan-versus-reality component

- **Module:** `web/`
- **Depends on:** U7, U8, U9, U10
- **Files:** `web/components/rassed/signed-chart.tsx`, `web/components/rassed/signed-chart.css`,
  `web/tests/signed-chart.test.tsx` (all new)
- **Change:** `<figure data-testid="chart-signed">`, three cumulative step lines as `<polyline>` (planned dashed,
  approved, signed) with direct `<text class="datum">` labels at the line ends (not colour only), month axis
  through the scale with `dir`, y from 0 to `niceMax`; notes for consultations excluded, lines without month,
  unlinked excluded and approved without signature (the "finding"); table month by month with monthly and
  cumulative values and the unit note. No SVG when the heading is `signed.empty`.
- **Tests:** vertices per polyline == months; `test_every_drawn_number_is_in_the_table`; empty series; planned
  only (`signed.noTrackedLots`) draws the planned line and flat zero lines; in `ar` the first month is to the
  right of the last.
- **Done when:** `npm run typecheck && npm test` green.

### U14: duration-per-step component

- **Module:** `web/`
- **Depends on:** U7, U8, U9, U10
- **Files:** `web/components/rassed/durations-chart.tsx`, `web/components/rassed/durations-chart.css`,
  `web/tests/durations-chart.test.tsx` (all new)
- **Change:** `<figure data-testid="chart-durations">`, one row per step: thin -> one `<circle>` per value; else a
  range `<rect>` p25..p75 with a median tick and min..max whiskers; the case count as `<text class="datum">` on
  the row; a step with 0 cases shows "0" and no mark; anomalies listed under the chart; table per step (cases,
  min, p25, median, p75, max, or the listed values when thin). The caption says what a case is ("un passage daté
  de l'étape par un marché").
- **Tests:** thin step shows exactly `values.length` circles; 0-case step has no mark but shows its count;
  `test_every_drawn_number_is_in_the_table`; anomalies listed; `ar` mirrors the day axis.
- **Done when:** `npm run typecheck && npm test` green.

### U15: plan-versus-actual component and step selector

- **Module:** `web/`
- **Depends on:** U7, U8, U9, U10
- **Files:** `web/components/rassed/plan-gap-chart.tsx`, `web/components/rassed/plan-gap-chart.css`,
  `web/tests/plan-gap-chart.test.tsx` (all new)
- **Change:** `<figure data-testid="chart-plan-gap">`, a step selector as links (`dashboardHref`, `aria-current`
  on the selected step, keyboard reachable without JS), one horizontal diverging `<rect>` per row around 0 (late
  to the reading end, early to the reading start, `dir`-aware), `<text class="datum">` "+N mois" per bar (a
  visible "0" for on-time rows), no bar for rows with a `reason` (the reason shown in the row and the table),
  notes for missing planned, missing actual and overdue not started; table.
- **Tests:** selected step marked `aria-current`; other steps link with filters kept; bars == rows without a
  reason; `test_reason_rows_listed_without_bar` (`no_planned_month` and `not_started`); `test_every_drawn_number_is_in_the_table`; `ar` mirrors late bars to the left; empty step
  shows its heading and no SVG.
- **Done when:** `npm run typecheck && npm test` green.

### U16: filter bar

- **Module:** `web/`
- **Depends on:** U7, U9
- **Files:** `web/components/rassed/filter-bar.tsx`, `web/components/rassed/filter-bar.css`,
  `web/tests/filter-bar.test.tsx` (all new)
- **Change:** a `GET` `<form>` to the same page with month inputs `start` / `end`, three `<select>` (all, each
  option with its count, `unset`), submit, a reset link, the "N of M lots" line and the undated note; it keeps the
  `step` parameter in a hidden input; an "invalid filter" notice for the values `parseDashboardQuery` dropped.
- **Tests:** options render counts, `unset` last, selected values pre-selected, hidden `step` present, invalid
  notice listed.
- **Done when:** `npm run typecheck && npm test` green.

### U17: ledger without animation

- **Module:** `web/`
- **Depends on:** U7, U9
- **Files:** `web/components/rassed/ledger.tsx` (new), `web/tests/ledger.test.tsx` (new)
- **Change:** server component `Ledger({ summary, locale, t, tDashboard })` reproducing today's ledger markup
  and classes (`.ledger`, `.ledger-cell`, `.ledger-cell-watched`, the `watch-frame` rect) with each value
  rendered as its final formatted number (`formatNumber`), no `Counter`, no client code. Keep the texts
  `dashboard.inProgress` and `dashboard.ofTotal` (the smoke reads them). Mark the total text
  `data-testid="ledger-total"`. Add the missing-dates count as a fifth small line when > 0.
- **Tests:** `test_ledger_renders_final_server_values` (each `summary` value appears formatted in the HTML, in
  `fr` and `ar`); `ledger-total` contains `21` for `lots == 21`; no `use client`, no `Counter` import (source
  check).
- **Done when:** `npm run typecheck && npm test` green.

### U18: the dashboard page

- **Module:** `web/`
- **Depends on:** U7, U11 to U17. Not on U6: its Done when (typecheck, vitest, build) never calls the API; the
  end-to-end check against the route is U19's, in wave 5.
- **Files:** `web/app/[locale]/(rassed)/rassed/page.tsx`, `web/lib/dashboard.ts`, `web/tests/dashboard.test.ts`,
  `web/tests/rassed-page.test.ts` (new)
- **Change:** the page takes `searchParams` (Next 16 promise, pattern of `alerts/page.tsx:27-30`), parses them,
  calls `apiGet<RassedDashboard>("/dashboard/rassed?" + query)` once, and renders, inside one element carrying
  `data-testid="rassed-dashboard"` that wraps everything: title, filter bar, ledger (U17), the timeline full
  width, signed beside durations, plan gap beside the watchlist (layout of section 6.1). No `Counter`, no
  `loading.tsx`, no `Suspense` around the charts (streamed content would land outside the marker). Keep the
  `ApiUnavailable` panel. Delete from `lib/dashboard.ts` only the helpers this page alone used (`summarize`,
  `statusCounts`, `pipeline`, `watchlist`) and their tests, after a search shows no other importer. Keep
  `deadlineGauge` and `lotNumber` (imported by `alerts/page.tsx:19` and `components/landing/previews.tsx:2`) and
  the constants `lib/alerts.ts` imports.
- **Tests:** `rassed-page.test.ts` (source-text, pattern of `tests/health.test.ts:94-98`):
  `test_page_imports_no_figure_helper_and_no_counter` (calls `/dashboard/rassed`, neither `/tenders` nor
  `/alerts`; imports none of the four deleted helpers, nor `deadlineGauge`, nor `@/components/counter`);
  `test_no_dashboard_component_is_a_client_component` (no `"use client"` in `components/rassed/*`); contains
  `data-testid="rassed-dashboard"`; no `Suspense` import. `health.test.ts` keeps passing unchanged.
- **Done when:** `npm run typecheck && npm test && npm run build` green; the typecheck covers the alerts page
  and the landing previews, so a helper removed while still imported fails it.

### U19: the smoke, stronger

- **Module:** `scripts/docker`, `platform/ops_tests`
- **Depends on:** U6 (the route), U9 (catalogue keys), U11 and U17 (the `overrun-<lot>` and `ledger-total`
  testids), U18 (the page structure). It runs alone in the last wave because its Done when is the image smoke on the built page.
- **Files:** `scripts/docker/smoke.sh`, `scripts/docker/smoke_pages.py`, `platform/ops_tests/test_smoke.py`
- **Change:**
  - The config also reads `web/messages/ar.json`. Rassed fr texts = the two existing ones plus
    `charts.timeline.title`, `charts.signed.title`, `charts.durations.title`, `charts.planGap.title`,
    `charts.watchlist.title`, `charts.simulated`. New check after the fr Rassed page: `GET /ar/rassed` with the
    user cookie, `follow=False`: status 200 (`PASS ar rassed page status`); the HTML contains `dir="rtl"`; the
    marker holds the Arabic values of the same five titles, the simulated label, `dashboard.inProgress` and
    `dashboard.ofTotal` with `{total}` replaced by `21` (Western digits, the `ar-TN` decision pinned by
    `format.test.ts::test_arabic_digits_are_western`) (`PASS ar rassed page rendered with data`). `smoke.sh`
    expects 11 PASS lines; `test_smoke.py:368` expects 4 web calls, all `follow=False`.
  - Chart elements and known numbers: a stdlib `HTMLParser` helper `marker_inventory(html, testid) -> dict[str,
    Inventory]` that, inside the marker element only (same rules as `_MarkerParser`: `script`, `style`,
    `template` ignored), maps each nested `data-testid` value to the count of `svg`, `rect`, `path`, `line`,
    `polyline`, `circle` and `text` start tags it contains and its whitespace-normalised text. Both the fr and the
    ar "rendered with data" checks require: the nested testids `chart-timeline`, `chart-signed`,
    `chart-durations`, `chart-plan-gap`, `watchlist`, `ledger-total`, `overrun-108`; `chart-timeline` with at
    least one `svg`, one `rect` and one `text`; `chart-signed` with at least one `svg` and one `polyline`;
    `ledger-total` text containing `21`; `overrun-108` text containing `3` (lot 108 of the synthetic set expires
    three days before the pinned `AS_OF`, asserted in Python by `test_planning_user_sees_risk`). Nothing else in
    the smoke changes.
- **Tests:** `test_marker_inventory_counts_chart_elements_inside_the_marker_only` (a hand-written HTML string:
  SVG elements outside the marker and inside a `template` are not counted, nested testids and their text are
  found, the serialized flight payload `"data-testid":"overrun-108"` does not count), plus the updated call
  count. `cd platform && pytest ops_tests -rs` green; the `images` job (run by the dispatcher via
  `/dockerize-local`) prints `SMOKE OK`.
- **Done when:** both above.

### U20: every optional source field, covered

- **Module:** `platform/modules/insights`
- **Depends on:** U3 (helpers with `blank=`), U4, U5 (builders)
- **Files:** `platform/modules/insights/tests/test_dashboard_missing_fields.py` (new)
- **Change:** tests only. A table `CASES: dict[tuple[str, str], str]` maps (model, optional field) to either the
  name of a test case in this file or `"not read"`. One case per field the builders read, each building a
  context with the field blanked through the helpers' `blank=` (or `plan_item(step=None)`, `match(plan_n=None)`,
  `risk(blank=...)`) and asserting the behaviour of the "Missing source fields" table: the response models
  validate, the record is kept, its reason or unknown mark is present, and the matching counter is incremented.
  Fields read: `TenderLot.lot_index`, `reference`, `nature`, `zone`, `directorate`, `plan_month`,
  `tuneps_insertion`, `opening`, `sent_for_evaluation`, `evaluation_report`, `commission_submission`,
  `board_date`, `signature_date`, `j60`, `j90`, `j120`, `j120_minus_45`; `PlanItem.planned` (`notify`,
  `publish`, each linked step); `PlanMatch.plan_n`; `StepGap.tracked_step`; `LotRisk.risk`,
  `signature_p10`, `signature_p50`, `signature_p90`.
- **Tests:** the cases above (named `test_blank_<model>_<field>`), and
  `test_every_optional_source_field_is_handled`: walks `model_fields` of `TenderLot`, `PlanItem`, `PlanMatch`,
  `StepGap` and `LotRisk` (from the `proc_contracts` and `proc_or` contracts), collects every field whose
  annotation admits `None` (and each `PlanItem.planned` step key the builders read), and fails if one is missing
  from `CASES`, or if a `CASES` entry names a test that does not exist in the module. A new optional field added
  to a source model therefore fails CI until it is classified.
- **Done when:** `cd platform && lint-imports && pytest modules/insights -rs` green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U7, U8, U10 | No dependency; insights contract, proc_or, and three disjoint web files sets |
| 2 | U3, U9 | U3 needs U1, U2; U9 needs U1, U7; insights loader files vs web catalogues |
| 3 | U4, U5, U11, U12, U13, U14, U15, U16, U17 | U4, U5 need U3 (U5 also U2); web components need U7 to U10; every file list is distinct (each unit creates its own files) |
| 4 | U6, U18, U20 | U6 and U20 need U4, U5; U18 needs U11 to U17 and not U6 (its checks never call the API); three disjoint file sets |
| 5 | U19 | Needs U6 (route) and U18 (page structure); verified by the image smoke on the whole build |

Unit sizes: every unit touches at most five files except U6 (six, justified in the unit).

## Test strategy

Three points of truth: the Semantics section of this plan (written from section 6.1 of the specification and the
decision-maker's rulings), the tests named per unit (written against those sentences, with boundary cases chosen
from the spec: the J120 day, one day past it, day 60 and day 120 of the dial, the 5-case threshold, the three band
cases, empty portfolio, one lot, missing dates, a step with no data, a restricted reader), and the code.

- Python: `cd platform && lint-imports && pytest -rs`. Builders are pure functions of a `DashboardContext`
  built in memory, so every edge case is constructed directly; the loader is tested for one call per source and
  for passing only dated lots to the simulation; the route is tested on the synthetic set generated at session
  start (21 lots, `AS_OF` 2026-11-27, J120 day and expired lots planted by `synthetic.py`) and on in-memory
  portfolios for missing dates, empty selections and performance. No test needs AFI data, so none skips; no
  `afi_data` test is added.
- Web: `npm run typecheck && npm test && npm run build` in the dispatcher's copy. Components are rendered with
  `react-dom/server` in the node environment (no jsdom needed: server components, no effects), with the real
  catalogues through `next-intl`'s `createTranslator`.
- Image: `/dockerize-local` runs `smoke.sh`, which checks the French and the Arabic dashboard in the raw server
  HTML, including chart elements and two known synthetic numbers.
- Not deterministic: the visual quality of the charts (spacing, legibility at 60rem). Browser QA with
  `/browser-verify` in both languages after the build, on the synthetic stack and on the pseudonymised demo set
  (`rassed demo-data`, local only), as a planning user and as an evaluation member.

## Edge cases

- Empty portfolio: every lot-based part empty with its empty heading, the planned line empty if the plan is
  empty; a filter that selects no lot: lot-based parts empty, the planned line per the plan-line rule
  (`signed.noTrackedLots`); the filter bar still offers every option.
- Exactly one lot; one tender with several lots (counted once in tender-level series; counted per distinct
  dated passage in durations).
- A lot on its J120 day (not expired, overrun 0), one day after (expired, overrun 1); a band fully before, across
  and fully after J120; a one-day band.
- An open-status lot with no opening or no J120 (kept, listed, counted, not simulated); a lot whose simulation
  raises (kept with `simulation_failed`); an opening date in the future (bar drawn, domain starts today).
- A restricted reader: same lots and dates, no band, no risk, no snapshot, no simulation run.
- A step with 0, 4 and 5 cases; five differently dated lots of one tender (five cases); a negative duration
  (excluded, listed).
- No signature date anywhere (the finding heading), a plan line without notify month, consultations.
- No confirmed plan link (three plan-gap steps empty, launch step still filled from the tracking table).
- Planned month equal to the current month (not yet overdue); a gap across a year boundary.
- Filter values with Arabic text or spaces (URL-encoded by `URLSearchParams`); an unknown value; `unset`.
- A few hundred lots: one simulation on the eligible lots, one route call, timeline rows in a scrolling
  container, the watchlist capped at 12 shown.

## Project rules

- **Numbers from code.** Every figure, percentile, fraction and heading choice is computed in `insights` or
  `proc_or` and tested; the page formats and draws, with no animation of numbers. No model is called by the route
  or the page.
- **Humans decide.** The dashboard is read-only; no action, no button that writes.
- **Data protection.** No model call. The response carries no amount, awardee, estimate, title or bidder
  (test). Risk outputs stay with the roles that read them today (rule 9). Failure logs carry the lot id and the
  exception class only. Pseudonymised demo data is used only locally for QA.
- **Simulated labelled.** Rule 4 above, in both languages.
- **Citations.** Not touched: no legal statement on this page beyond the existing footer.
- **Languages.** French and Arabic catalogues, parity test, Arabic plural forms, RTL axes and dial, locale dates
  with Western digits as the existing i18n gives them.
- **Module boundaries.** `insights` reads `proc_contracts.contract`, `proc_or.contract` and
  `identity.contract` (for `Role`) only; the adapter reads `insights.contract` and `identity.contract` only;
  `lint-imports` in every Python unit's Done when.

## Interaction surface

- **Contract functions changed:** `insights.contract.expiry_watchlist`, `portfolio_status`, `bottlenecks`,
  `plan_vs_reality` change signature (they raised before). Searched consumers: only `insights/tests/test_contract.py`
  and the module's own service; the worker uses `CAPTURED_EVENTS`, `capture`, `rebuild_recent_summaries`
  (`app/worker.py:17,39,97`), untouched. `proc_or.contract` gains `observed_step_durations` and `lot_risks_for`;
  `open_lot_risks`, `tender_risk`, `save_all` and the risk code are unchanged for their callers.
- **Routes:** one new `GET /dashboard/rassed`; `POLICY` and `LITERAL_MATRIX` updated together. Its parametrised
  access tests call it with no query: it must answer 200 on the synthetic set for every `READ_TENDERS` role.
- **Schema:** none. No table, no migration.
- **Roles:** route `READ_TENDERS`; risk parts `RISK_READERS` = `PLANNING`, kept equal by a test, so a change of
  the planning roles in `access.py` fails CI until insights follows. `legal_admin` and `super_admin` get 403 from
  the API; the web shell lets `legal_admin` into the Rassed area (`web/lib/access.ts`), where the page shows the
  existing "unavailable" panel, as it does today with `/tenders`.
- **Events and jobs:** none. The dashboard reads on demand; the nightly insights job is unchanged.
- **Screens:** `/[locale]/rassed` only, both languages. The alerts register (`/rassed/alerts`) keeps its own
  data. `web/lib/dashboard.ts` constants stay for `lib/alerts.ts`. `Counter` stays for the landing and sign-in
  pages. The landing page's `OfferDial` is untouched.
- **Smoke and CI:** `smoke.sh`, `smoke_pages.py`, `ops_tests/test_smoke.py` change together (U19).
  `web/Dockerfile` already copies `components` and `lib`; no new top-level folder.

## Risks and open questions

- Settled 1 (Recharts, for the team): the decision-maker ruled for Recharts unless it is shown unable to meet
  the requirements. The probe recorded in the Approach shows that Recharts 3.10.1 and 3.11.2 render no SVG on
  the server, so the plan keeps hand-written server SVG and adds no dependency. CLAUDE.md's stack line is left
  unchanged; the team may amend it ("Recharts for client-only charts; server SVG where the smoke or no-JS
  reading must see the chart").
- Non-blocking 2: procedure filter = `nature` (ordinary / simplified / framework), the only procedure field on a
  tracked lot. The plan's own `procedure` column is not used.
- Non-blocking 3: chart 2 mixes units by design of the spec (plan lines for planned, tenders for actual; a plan
  line can carry several relaunched tenders). Shown in the table caption; assumption proceeded on.
- Non-blocking 4: the tracking sheet's "Difference" column is not imported; the launch gap is recomputed in months
  from the two imported dates, the same unit as the plan-link steps.
- Settled 5: `test_access.py:228` keeps its hand sum and U6 adds `+ 1` (confirmed by the decision-maker).
- Performance: one 10 000-draw simulation per eligible lot per page load for planning users, none for other
  readers. The 300-lot test bounds it at 20 s on CI; if real use is slow, lower `n_runs` for the dashboard only
  after the decision-maker accepts a band that may differ slightly from the tender file.
- Open blocker issues: none (#11, #45, #51, #52 closed).

### Where the specification and the issue differ (the specification wins)

- The issue lists plan items R1-11, R1-17, R1-18; section 6.1's layout (R1-12) also places "projets en attente de
  validation" beside the watchlist. Ruling 8 limits this issue to the four charts and the watchlist; that panel
  belongs to the trust-gate work and is left out.
- R1-17's "variante scénario" belongs to the planning screen (R1-19, #75): out of scope.
- The issue says "planned vs actual per tender"; the specification fixes the default step (launch, from the
  tracking table, without matching) and limits other steps to tenders linked to the plan: the plan follows the
  specification (confirmed links only).
- R1-17 asks for headings "computed in French and Arabic" in insights: the server computes the sentence choice
  and every number; the words are catalogue templates (see Approach).

## Verification

1. `cd platform && lint-imports && pytest -rs` (no skip outside `afi_data`).
2. Web copy: `npm run typecheck && npm test && npm run build`.
3. `/dockerize-local`: images build, `smoke.sh` prints `SMOKE OK` with 11 PASS lines.
4. Browser (`/browser-verify`): sign in as a procurement officer, open `/fr/rassed` then `/ar/rassed`; check the
   timeline (expired lots on top with "+N j", the today line, the band and its orange-red part past J120 only),
   the three other charts, each "voir les données" table opened by keyboard, the filters (choose a zone, a period;
   the counts and headings change; reset), the step selector, the mirrored axes and dials in Arabic, the numbers
   shown at once with no counting. Then as an evaluation member: same page, no band, no risk, the restricted
   notice.
5. Regression signal after merge: the smoke's Arabic check, a 4xx/5xx on `/dashboard/rassed` (the page shows
   "unavailable"), or a heading test failing on a new key.

## Out of scope

- The pending-drafts panel of the section 6.1 layout (trust gate), the scenario variant and before/after timeline
  (R1-19, #75), the tender file (#53).
- Phase 2 charts (R2-07), exports, a simulation cache.
- Changing the alerts register, the landing page dial or the `Counter` component itself.
- Guarding `proc_or/risk.py` against lots without dates (other callers, such as `open_lot_risks` and `save_all`,
  keep today's behaviour; worth a follow-up issue).

## Design review

Round 1: audit and red team on Codex (`gpt-6.1-sol`, effort `max`), both reports valid. Rulings by the
decision-maker on each finding are applied above.

- **Audit verdict:** DO NOT IMPLEMENT
- **Red team verdict:** DO NOT IMPLEMENT
- **Raised and fixed:**
  - Blocker (both): `open_lot_risks` on the whole portfolio crashes on a lot without opening or J120
    (`risk.py:89,93`). Now the loader passes only dated, eligible lots to the new `proc_or.contract.lot_risks_for`,
    which also isolates any other per-lot failure; undated lots are kept, listed with reason `missing_dates` in
    the timeline table and the watchlist, and counted in the summary (rule 3; U2, U3, U4; route test
    `test_lots_without_dates_do_not_break_the_route`). `risk.py` is not changed.
  - Major (both): risk disclosure broadened to `READ_TENDERS`. Now the risk parts go to `RISK_READERS` =
    `PLANNING` only, the simulation is not run for others, and the page shows a restricted notice (rule 9; U1,
    U3, U6, U11, U12; tests for a planning user and an evaluation member through the route).
  - Major (audit): empty-result promises conflicted. One rule now (rule 10), with `signed.noTrackedLots` and two
    named tests, in the builder and through the route.
  - Major (both): `Counter` animated intermediate numbers in the browser. The ledger is now a server component
    with final values (U17), the page imports no `Counter`, and no dashboard component is a client component
    (rule 1).
  - Major (audit): today could fall outside a future-only timeline. The domain now always includes today (rule
    11, `test_future_only_openings_domain_starts_today`).
  - Major (audit): the timeline table omitted the drawn overrun. The table now has days-left and overrun columns
    with their stated relation, and every chart has `test_every_drawn_number_is_in_the_table` over `datum` texts
    (rule 6).
  - Major (audit): the dial test could not tell 120 from 121. Fractions are now stated and tested at days 0, 60,
    120, 121 and 130, milestone fractions at 61, 76, 91, 121 days, and the Arabic arc direction is tested (U4,
    U8, U12).
  - Major (red team): a fully overdue band produced an inverted neutral segment. The server now returns
    `before_j120` / `after_j120` spans for the three cases, never inverted, drawn with a non-negative width;
    three named tests in Python and one in the component (Semantics, U4, U8, U11).
  - Major (red team) / minor (audit): durations are deduplicated per tender and date pair, not per tender. The
    plan now states what one case is (one dated passage of a step by a tender) and why (the simulation samples the
    same thing), keeps the threshold on that count, and tests five differently dated lots of one tender (U2, U5,
    U14).
  - Major (red team): the Arabic smoke did not prove data-backed rendering. Both languages now check `21` in
    `ledger-total` and `3` in `overrun-108` inside the marker, in the Arabic locale's Western digits (U19).
  - Major (audit): the smoke unit shared a wave with the page it depends on. It is now alone in wave 5 (U19).
  - Minor (audit): units above five files. U1 split into U1 and U3, U5 web lib into U7 and U8, U7 into U9 and
    U10, U8 to U10 into U11 to U16, and a new ledger unit U17; U6 keeps six files, justified in the unit.
- **Raised and rejected:** none.
- **Could not be checked:** the rendered accessibility, the Docker smoke and the bilingual pages before
  implementation; the reviewers did not reproduce the Recharts probe (it is recorded with versions and outputs in
  the Approach).

Round 2 (final, no further round): audit **SOUND WITH FIXES**, red team **DO NOT IMPLEMENT** on one blocker.
All findings fixed under the decision-maker's rulings; none rejected.

- Blocker (red team): a linked plan step with no planned month (`StepGap.planned=None`, present in the
  synthetic plan) failed `planned_month: str`. Every optional date of the contract is now typed optional; rows
  without a planned or actual month are kept with a reason, drawn without a bar, listed and counted; the
  "Missing source fields" table states the behaviour for every optional source field read; rule 12, U20
  (`test_every_optional_source_field_is_handled` and one `test_blank_*` case per field), U5
  `test_linked_step_without_planned_month_is_kept`, U6 `test_partial_records_do_not_break_the_route`.
- Major (both): the watchlist compared `as_of` with J60 / J90, which may be null independently of opening and
  J120. Missing checkpoints are now unknown marks and the band `unknown` when it cannot be decided (U4
  `test_missing_checkpoints_are_unknown_not_a_crash`).
- Major (both): linked gaps took the actual month from every lot of the tender. The actual month now comes from
  the selected lots only, in insights; `StepGap.planned/actual/months_late` are not read (U5
  `test_linked_gap_uses_selected_lots_only`, the reviewers' June/July/February case).
- Major (both): integers formatted before ICU plural selection broke counts of 1000 and more. Counts now reach
  the translator as numbers (U7 `test_heading_counts_stay_numbers`; U9 `test_plural_category_and_digits` at 0, 1,
  2, 3, 11, 100, 101, 1000, 1234 in both languages).
- Major (audit): `deadlineGauge` has other importers. Only `summarize`, `statusCounts`, `pipeline`, `watchlist`
  are deleted; `deadlineGauge` and `lotNumber` stay; U18's typecheck covers the other pages.
- Major (audit): the empty-selection route fixture could not exist in the synthetic set. The route test now
  builds its own fixture (two lots launched in March, one plan line published and notified in June, period June)
  (U6 `test_period_with_no_lot_keeps_planned_line_through_the_route`).
- Minor (both): U18 declared a dependency on U6 inside wave 4. The dependency is dropped with the reason (its
  checks never call the API) and moved to U19, which is in wave 5.
