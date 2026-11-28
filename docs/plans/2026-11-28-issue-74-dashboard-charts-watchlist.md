# Rassed: dashboard with the four phase 1 charts and the watchlist

- **Issue:** #74 (kata `qq2j`)
- **Status:** Draft
- **Kind / product:** features · rassed
- **Base:** `origin/main` at `51d2827`
- **Branch / worktree:** `issue-74-dashboard-charts-watchlist`, `AFI-wt/issue-74-dashboard-charts-watchlist`
- **Modules touched:** `platform/modules/insights`, `platform/modules/proc_or` (one contract function), `platform/app` (route wiring, access), `web/`, `scripts/docker/` (smoke)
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
recompute. The `insights` module already owns the four dashboard views as contract stubs, so the series live
there, behind one typed route with the Rassed read policy.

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
- `platform/modules/proc_or/contract.py:102-122` `LotRisk` carries `j120, days_left, risk, simulated, label, signature_p10/p50/p90` (`:116`); `contract.py:354` `open_lot_risks(settings) -> (list[LotRisk], RunInfo)` covers open lots only; expired lots get `risk=1.0`, label "constaté" and no percentiles. `ORSettings` (`contract.py:27`): `n_runs=10_000`, `seed=42`. Draws are seeded per lot, so results are stable for a seed and an `as_of`. `RunInfo` (`contract.py:125`) carries `thin_steps`, `observed_samples`, `data_anomalies`.
- `platform/modules/proc_or/durations.py:10-40`: `TRANSITIONS` over `STEPS`, `THIN_SAMPLES = 5`, `observed_durations(lots, as_of)` returns per-step sorted day arrays, one value per tender, and negative durations as `DataAnomaly` (`contract.py:71`). It is not exposed by the contract.
- Today's date everywhere is `kernel.config.get_settings().today()` (`kernel/config.py:206`, `AS_OF` env, pinned to 2026-11-27 in pytest and in `.env.example`).

Web:

- `web/app/[locale]/(rassed)/rassed/page.tsx:24` fetches `/tenders` and `/alerts`; `:41` holds the only marker, `<section className="ledger" data-testid="rassed-dashboard">`, around the four ledger cells only. Counts come from `summarize`, `statusCounts`, `pipeline`, `watchlist`, `deadlineGauge` in `web/lib/dashboard.ts`: the browser side computes figures today.
- `web/i18n/routing.ts`: locales `fr`, `ar`; `<html dir>` set from `lib/locale.ts`. Dates and numbers use `Intl` with `ar-TN` / `fr-TN` inline in four places, no shared helper. Node 22 ICU resolves `ar-TN` to Western digits (`numberingSystem: "latn"`, checked while planning); the plan keeps that decision.
- `web/tests/i18n.test.ts`: fr and ar have identical keys, none empty, every Arabic value contains Arabic script.
- `web/vitest.config.ts`: environment `node`, include `tests/**/*.test.ts` only; no jsdom, no component test.
- `web/package.json`: no chart library; `web/Dockerfile` runs `npm ci` from the tracked lock file and copies `app components i18n lib messages public`.
- `web/components/landing/offer-dial.tsx`: a fixed marketing dial with no value prop.

Verification:

- `.github/workflows/tests.yml`: Python job runs `lint-imports` then `pytest -rs` with `AFI_TESTS_FORBID_SKIPS=1` (a skip without `afi_data` fails, `kernel/pytest_skip_gate.py`); web job runs `npm ci`, typecheck, vitest, build; `images` job runs `scripts/docker/smoke.sh --no-build`.
- `scripts/docker/smoke.sh:266-269` builds the expected texts from `web/messages/fr.json` (`dashboard.inProgress`, `dashboard.ofTotal` with `21`); `:282` requires exactly 9 `PASS` lines. `scripts/docker/smoke_pages.py` reads raw server HTML (no JS), collects the text inside the `rassed-dashboard` element only, and ignores `script`, `style`, `template`. `platform/ops_tests/test_smoke.py:368` pins `len(web_calls) == 3`.
- `platform/app/access.py:17-25` `READ_TENDERS` (the policy of `GET /tenders` and `GET /alerts`); `POLICY` keyed `(METHOD, path template)`, unlisted routes denied. `platform/app/tests/test_access.py:228` hand-sums the route count (`18 + 2 + ... + 3`) against `LITERAL_MATRIX` (`:173-219`).

**What does not exist**

- No chart series, filter, heading or "see the data" output anywhere; the four insights views are stubs.
- No route for insights; no `insights/adapters/`.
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
`rassed_dashboard(filters)`, that the route calls so the Monte Carlo run happens once per page load.

**One route.** `GET /dashboard/rassed` in a new `modules/insights/adapters/http.py`, policy `READ_TENDERS`
(the same as `/tenders` and `/alerts`, which the page uses today). Query parameters: `start`, `end`
(`YYYY-MM`), `zone`, `procedure`, `directorate`. It returns `RassedDashboard` (below). The web page makes one
call instead of two.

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

1. *No figure is computed in the browser.* Every number, date and percentage the page shows is a field of the
   route's response, formatted only. Tests: `web/tests/rassed-page.test.ts::test_page_imports_no_figure_helper`
   (the page imports none of `summarize`, `statusCounts`, `pipeline`, `watchlist`, `deadlineGauge`, which are
   deleted), and each component test asserts the table cells equal the series values formatted, and that the
   number of bars / points drawn equals the number of series rows.
2. *Expiry boundary.* A lot is expired when `as_of > j120` (`days_left < 0`); on J120 itself it is not expired
   and has `overrun_days == 0`. The band part after J120 starts at `j120 + 1 day` and exists only if
   `p90 > j120`. Tests: `test_dashboard_timeline.py::test_lot_on_j120_day_is_not_expired`,
   `::test_lot_one_day_past_j120_is_expired_with_overrun_1`, `::test_band_touching_j120_has_no_after_part`.
3. *One simulation per request, on the whole portfolio.* `open_lot_risks` is called once per
   `rassed_dashboard` call, on all lots, with `ORSettings()` defaults (seed 42, 10 000 draws, the same as the
   tender file), and filters only select rows afterwards, so a lot's band never changes with the filter.
   Tests: `test_dashboard_context.py::test_loader_calls_each_source_once`,
   `test_dashboard_timeline.py::test_band_is_the_same_with_and_without_filter`.
4. *Simulated is labelled.* Every band, percentile and risk carries `label == "simulé"` and the page prints
   the simulated label (fr "simulé", ar "محاكاة") next to every band legend, in the table column header, on the
   watchlist risk cell and in the snapshot line (date, seed, draws). Typical step ranges and plan gaps are
   observed and carry no such label. Tests: `test_dashboard_timeline.py::test_every_band_is_labelled_simulated`,
   `web/tests/offer-timeline.test.tsx` (both locales), `web/tests/watchlist.test.tsx`.
5. *A heading never says something false.* Key selection is tested per edge case in Python (empty portfolio,
   one lot, all expired, none expired, step with no data, no signature dates); the web test renders every key in
   both locales with the counts 0, 1, 2, 3, 11, 100 and asserts no `{` remains and the number is present.
6. *No confidential field leaves the route.* The response contains no amount, awardee, estimate, object
   (title) or bidder. Test: `app/tests/test_api_rassed_dashboard.py::test_response_carries_no_confidential_field`
   walks the JSON keys.
7. *Mirroring.* In Arabic every horizontal axis runs right to left: an earlier date has a larger x.
   Tests: `web/tests/chart-scale.test.ts::test_rtl_earlier_date_is_to_the_right`, and each chart test asserts
   the J120 / overrun direction in `ar`.
8. *The smoke does not weaken.* The marker element wraps the whole dashboard; the smoke keeps its two texts and
   adds the five chart titles and the simulated label, and a new Arabic page check (`dir="rtl"`, marker, Arabic
   titles). In both languages it also counts the rendered chart elements (SVG, bars, lines, text) inside each
   chart's testid within the marker. PASS count 9 -> 11, web calls 3 -> 4. Test:
   `ops_tests/test_smoke.py::test_marker_inventory_counts_chart_elements_inside_the_marker_only`.

### The response contract (fixed here so Python and web build in parallel)

All dates are ISO `YYYY-MM-DD` strings, months `YYYY-MM`. Python models live in
`platform/modules/insights/contract.py`; the TypeScript mirror in `web/lib/rassed-dashboard.ts` uses the same
field names (snake_case).

```text
DashboardFilters      start: str|None, end: str|None, zone: str|None, procedure: str|None, directorate: str|None
                      (zone/procedure/directorate: a value, or the sentinel "unset" meaning "field is empty")
Heading               key: HeadingKey, params: dict[str, int | str]
FilterOption          value: str, count: int                       # count over all lots, before filtering
RassedDashboard
  as_of: date
  filters: AppliedFilters   = DashboardFilters + lots_total: int, lots_selected: int, undated_excluded: int
  options: FilterOptions    zones, procedures, directorates: list[FilterOption]  (sorted by value; "unset" last)
  summary: Summary          lots, in_progress, under_evaluation, alerts, urgent, j120_expired: int
  timeline: OfferTimeline
  signed: SignedSeries
  durations: StepDurations
  plan_gaps: PlanGaps
  watchlist: Watchlist
  simulation: SimulationSnapshot  label="simulé", as_of: date, seed: int, n_runs: int, thin_steps: list[str]

OfferTimeline   rows: list[TimelineRow], today: date, domain_start: date|None, domain_end: date|None,
                excluded_no_opening: int, heading: Heading
TimelineRow     lot_id, n, lot_index: int|None, reference: str|None, status, opening: date, j120: date,
                days_left: int, expired: bool, overrun_days: int, band: Band|None, risk: float|None,
                risk_display: str|None, flags: list[str]
Band            p10: date, p50: date, p90: date, after_j120_start: date|None, label="simulé"

SignedSeries    months: list[MonthPoint], consultations_excluded: int, plan_lines_without_month: int,
                plan_lines_unlinked_excluded: int, approved_without_signature: int, heading: Heading
MonthPoint      month: str, planned: int, approved: int, signed: int,
                planned_cum: int, approved_cum: int, signed_cum: int

StepDurations   steps: list[StepDuration], anomalies: list[DurationAnomaly], thin_threshold: int, heading: Heading
StepDuration    step: str, cases: int, thin: bool, values: list[int], median: int|None,
                p25: int|None, p75: int|None, min: int|None, max: int|None
DurationAnomaly n: int, step: str, days: int

PlanGaps        default_step: "launch", steps: list[PlanGapStep]
PlanGapStep     step: "launch"|"open_offers"|"purchasing_commission"|"send_to_markets_commission",
                source: "tracking"|"plan_link", rows: list[PlanGapRow], missing_planned: int,
                overdue_not_started: int, heading: Heading
PlanGapRow      n: int, planned_month: str, actual_month: str|None, months_late: int|None

Watchlist       rows: list[WatchRow], total: int, shown: int, heading: Heading
WatchRow        lot_id, n, lot_index, reference, status, opening: date, j120: date, days_left: int,
                elapsed_days: int, window_days: int (121), dial_fraction: float (0..1),
                band: "safe"|"watch"|"critical"|"expired", milestones: list[DialMark],
                next_milestone: DialMark|None, risk: float|None, risk_display: str|None, risk_label: str|None
DialMark        key: "j60"|"j120_minus_45"|"j90"|"j120", date: date, fraction: float
```

`HeadingKey` and the params of each key (the closed list; the web test reads it from `contract.py`):

| Key | Chosen when | Params |
| --- | --- | --- |
| `timeline.empty` | no row | none |
| `timeline.expired` | at least one expired row | `expired`, `total` |
| `timeline.atRisk` | none expired, at least one band with `after_j120_start` | `atRisk`, `total` |
| `timeline.allWithin` | rows exist, none expired, no band past J120 | `total` |
| `signed.empty` | no month has planned, approved or signed > 0 | none |
| `signed.noSignatureDates` | approved_cum at the last month > 0 and signed_cum is 0 | `approved`, `plannedToDate` |
| `signed.progress` | otherwise | `signed`, `plannedToDate`, `atMonth` |
| `durations.empty` | every step has 0 cases | none |
| `durations.allThin` | cases exist but every step is thin | `cases` |
| `durations.slowest` | at least one non-thin step: the one with the largest median (ties: earliest step) | `step`, `median`, `cases` |
| `planGap.empty` | the step has no row | `step` |
| `planGap.late` | at least one row with `months_late > 0` | `late`, `total`, `step` |
| `planGap.noneLate` | rows exist, none late | `total`, `step` |
| `watchlist.empty` | no row | none |
| `watchlist.count` | rows exist | `total`, `shown` |

Params named `*Month` or `*Date` are ISO strings the web formats by locale; `step` is a step key the web
translates; every other param is an integer.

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
- **Summary** (the ledger, previously computed in TypeScript, same definitions): `lots` = selected lots;
  `in_progress` = lots not in `not_launched`, `signed`, `unsuccessful`; `under_evaluation` = status
  `under_evaluation`; `alerts` = `list_alerts(as_of)` entries of selected lots; `urgent` = those at level
  `escalation` or `overdue`; `j120_expired` = number of expired timeline rows (so the ledger and the timeline
  heading can never disagree; test).
- **Timeline rows**: selected lots with status in `opened, under_evaluation, evaluated, at_commission,
  approved_waiting_signature` (or `published` with an opening date) and an `opening` date. Open lots without
  an opening date are counted in `excluded_no_opening`. `days_left = (j120 - as_of).days`;
  `overrun_days = max(0, -days_left)`. Band from the lot's `LotRisk` (`signature_p10/p50/p90`); none for
  expired lots or when `proc_or` returned none (flag `no_simulation`). Order: expired first by `overrun_days`
  descending, then the others by `j120` ascending; ties by `lot_id`. `domain_start` = earliest opening,
  `domain_end` = latest of `today`, every `j120`, every `p90`; both null when empty.
- **Signed series**: months = `start..end` if both set, else January..December of `as_of.year` (the spec's
  "sur 2026"). `planned`: plan lines with `kind == "tender"` (consultations counted in
  `consultations_excluded`) whose `planned["notify"]` falls on that month; lines with no notify month counted
  in `plan_lines_without_month`. When a period is set, a plan line counts only if its `planned["publish"]`
  month is in the period (the same "launched in the period" rule as lots). When zone, procedure or directorate
  is set, a plan line counts only if it has a confirmed link to a selected tender; the others are counted in
  `plan_lines_unlinked_excluded`. `approved` / `signed`: per tender reference `n` (lots of one tender count
  once), the month of the earliest `board_date` / `signature_date` among its selected lots. Unit: plan line
  for planned, tender for actual (shown in the table caption). `approved_without_signature`: tenders with a
  board date and no signature date. Events outside the axis are not counted; cumulative values start at 0 on
  the first axis month.
- **Step durations**: `proc_or.contract.observed_step_durations(selected lots, as_of)` (new, U2). One entry per
  transition in `STEPS` order, entries with 0 cases kept. `thin = cases < thin_threshold` (5, from `proc_or`).
  When thin, `values` lists every observed duration and `median/p25/p75` are null (one point per case, as the
  spec says); when not thin, `values` is empty and `median, p25, p75` use `numpy.quantile(..., method="lower")`
  so every shown value is an observed day count; `min`, `max` always when cases > 0. Negative durations are
  excluded and listed in `anomalies`.
- **Plan gaps**: step `launch` (default, source `tracking`, no matching): per selected tender `n`, planned month
  = month of the earliest `plan_month`, actual = month of the earliest `tuneps_insertion`, `months_late =
  (actual year*12 + month) - (planned year*12 + month)`, null if no actual. Tenders without `plan_month` count
  in `missing_planned`; rows without actual and a planned month before `as_of`'s month count in
  `overdue_not_started`. Steps `open_offers`, `purchasing_commission`, `send_to_markets_commission` (source
  `plan_link`): from `match_plan()` entries with `status == "confirmed"` whose tender is selected, using their
  `StepGap` for that step. Rows ordered by `months_late` descending, nulls last, then `n`.
- **Watchlist**: the same rows and order as the timeline; `total` rows, the first 12 shown. `elapsed_days =
  (as_of - opening).days`; `dial_fraction = clamp(elapsed_days / 121, 0, 1)`; `milestones` from the lot's
  `j60`, `j120_minus_45`, `j90`, `j120` dates (fraction = days from opening / 121); `band` = `expired` if
  expired, else `critical` if `as_of >= j90`, `watch` if `as_of >= j60`, else `safe`; `next_milestone` = the
  first milestone with date `>= as_of`.

### Rejected

- Recharts: probed, renders no SVG on the server (evidence above).
- Rendering headings as full sentences in Python: the catalogue is the single home of words (and the i18n
  parity test guards it); the server still chooses the sentence and every number.
- A cache of Monte Carlo results: one run per request at 10 000 draws is bounded (perf test) and a cache would
  need a data fingerprint and invalidation on import; not worth it for phase 1.
- Running the simulation on the filtered lots: the band of a lot would change with the filter.

## Work units

Every unit: no package install, no virtual environment, no service start. Python checks run from `platform/`
in the environment the dispatcher provides; web checks run in the dispatcher's copy of `web/`. Do not write an
issue number in code or comments.

### U1: insights contract, filters and context loader

- **Module:** `platform/modules/insights`
- **Depends on:** none
- **Files:** `platform/modules/insights/contract.py`, `platform/modules/insights/service.py`,
  `platform/modules/insights/dashboard_context.py` (new), `platform/modules/insights/dashboard.py` (new),
  `platform/modules/insights/tests/dashboard_helpers.py` (new), `platform/modules/insights/tests/test_contract.py`,
  `platform/modules/insights/tests/test_dashboard_context.py` (new)
- **Change:**
  - In `contract.py`, delete `WatchlistItem`, `PortfolioStatus`, `StepBottleneck`, `PlanGap` and the four stub
    functions, and add every model of the response contract above, `HeadingKey` as a `Literal` of the 15 keys,
    and these functions (each lazily imports its implementation, the pattern of the existing contract):
    `rassed_dashboard(filters: DashboardFilters) -> RassedDashboard` (in `dashboard.py`),
    `portfolio_status(filters) -> Summary`, `offer_timeline(filters) -> OfferTimeline`,
    `expiry_watchlist(filters) -> Watchlist` (U3's `dashboard_timeline.py`),
    `signed_plan_vs_reality(filters) -> SignedSeries`, `bottlenecks(filters) -> StepDurations`,
    `plan_vs_reality(filters) -> PlanGaps` (U4's `dashboard_plan.py`). Each single-chart function is
    `build_x(load_context(filters))`. `PLANNED` becomes empty and `health()` reports the module like a built
    module (read `kernel` `stub_health` / another built module's `health` and follow it). Remove the four stubs
    and `_planned` from `service.py`.
  - `dashboard_context.py`: `DashboardContext` (dataclass, frozen): `as_of`, `filters`, `all_lots`, `lots`
    (selected), `plan`, `matches: PlanMatchReport`, `alerts`, `risks: dict[str, LotRisk]`, `run_info`,
    `settings: ORSettings`. `parse_month`, `validate_filters(filters)` raising `ValueError` with a French message
    (the route turns it into 422), `launch_month(lot)`, `select_lots(lots, filters) -> (selected,
    undated_excluded)`, `filter_options(lots) -> FilterOptions`, and `load_context(filters, as_of=None)` which
    calls `proc_contracts.contract.list_tenders()`, `list_plan()`, `match_plan()`, `list_alerts(as_of=as_of)`
    and `proc_or.contract.open_lot_risks(ORSettings())`, each exactly once; `as_of` defaults to
    `kernel.config.get_settings().today()`.
  - `dashboard.py`: `rassed_dashboard(filters)`: validate, `load_context` once, call the six builders (U3:
    `build_summary`, `build_timeline`, `build_watchlist`; U4: `build_signed`, `build_durations`,
    `build_plan_gaps`), each `(ctx) -> model`, imported inside the function; assemble `AppliedFilters`,
    `FilterOptions`, `SimulationSnapshot` (from `ctx.settings` and `ctx.run_info.thin_steps`).
  - `tests/dashboard_helpers.py`: `AS_OF = date(2026, 11, 27)`, `lot(n, status, lot_index=None, zone=None,
    directorate=None, nature=None, **step_day_offsets) -> TenderLot` (J milestones derived from opening + 61 /
    76 / 91 / 121), `risk(lot, p10, p50, p90)` -> `LotRisk`, `plan_item(...)`, `context(lots, plan=(), matches=None,
    alerts=(), risks=None, filters=None, as_of=AS_OF)` building a `DashboardContext` without I/O (selection
    via `select_lots`). Do not import `proc_contracts.tests` (import-linter forbids it).
- **Tests:** `tests/test_dashboard_context.py`: month format and `start > end` and > 36 months rejected; 36
  accepted; each filter alone and combined; `unset` matches empty fields; unknown value selects nothing; launch
  month fallback order (tuneps, then opening, then plan_month); undated lots kept without bounds and counted when
  a bound is set; boundary months inclusive; options counted before filtering with `unset` last;
  `test_loader_calls_each_source_once` (monkeypatch the five contract functions with counters). Update
  `tests/test_contract.py`: health is no longer a stub; the stub test goes.
- **Done when:** `cd platform && lint-imports && pytest modules/insights -rs` green.

### U2: proc_or exposes observed step durations

- **Module:** `platform/modules/proc_or`
- **Depends on:** none
- **Files:** `platform/modules/proc_or/contract.py`, `platform/modules/proc_or/tests/test_contract_step_durations.py` (new)
- **Change:** add `StepDurationSamples(step: str, days: list[int])`, `ObservedStepDurations(steps:
  list[StepDurationSamples], anomalies: list[DataAnomaly], thin_threshold: int)` and
  `observed_step_durations(lots: list[TenderLot], as_of: date | None = None) -> ObservedStepDurations`, a thin
  wrapper over `durations.observed_durations` and `THIN_SAMPLES`: one entry per transition in order (target step
  names), sorted ascending, empty lists kept. `durations.py` is unchanged.
- **Tests:** empty lots -> six steps, all empty, no anomaly; one tender with two lots sharing dates counts once;
  a negative duration is excluded and listed with its `n` and step; `as_of` hides a transition ending after it;
  a transition ending on `as_of` is kept; `thin_threshold == 5`.
- **Done when:** `cd platform && lint-imports && pytest modules/proc_or -rs` green.

### U3: timeline, watchlist and summary builders

- **Module:** `platform/modules/insights`
- **Depends on:** U1
- **Files:** `platform/modules/insights/dashboard_timeline.py` (new),
  `platform/modules/insights/tests/test_dashboard_timeline.py` (new),
  `platform/modules/insights/tests/test_dashboard_watchlist.py` (new)
- **Change:** `build_summary(ctx) -> Summary`, `build_timeline(ctx) -> OfferTimeline`,
  `build_watchlist(ctx) -> Watchlist`, exactly as the Semantics section says, including heading key choice.
- **Tests (`dashboard_helpers.context`):** empty portfolio (`timeline.empty`, `watchlist.empty`, summary all 0,
  domain null); one lot; `test_lot_on_j120_day_is_not_expired`; `test_lot_one_day_past_j120_is_expired_with_overrun_1`;
  expired rows first ordered by overrun then by J120; expired lot has no band even if a `LotRisk` with
  percentiles is given; `test_band_touching_j120_has_no_after_part` (p90 == j120); p90 = j120 + 1 gives
  `after_j120_start == j120 + 1`; p10 after J120 gives `after_j120_start == p10`; open lot without opening counted
  in `excluded_no_opening`; lot with missing risk gets flag `no_simulation` and no band;
  `test_band_is_the_same_with_and_without_filter`; `test_every_band_is_labelled_simulated`; heading keys
  `expired`, `atRisk`, `allWithin` with their params; summary `j120_expired` equals the expired row count; urgent
  counts escalation and overdue only; alerts of unselected lots not counted. Watchlist: dial fraction 0 at
  opening day, 1 on and after J120 (clamped), band thresholds on the J60 and J90 days themselves, next milestone on
  its own day, 13 rows -> `total 13, shown 12`, risk label "simulé".
- **Done when:** `cd platform && pytest modules/insights -rs` green.

### U4: signed, durations and plan-gap builders

- **Module:** `platform/modules/insights`
- **Depends on:** U1, U2
- **Files:** `platform/modules/insights/dashboard_plan.py` (new),
  `platform/modules/insights/tests/test_dashboard_signed.py` (new),
  `platform/modules/insights/tests/test_dashboard_durations.py` (new),
  `platform/modules/insights/tests/test_dashboard_plan_gaps.py` (new)
- **Change:** `build_signed(ctx) -> SignedSeries`, `build_durations(ctx) -> StepDurations` (calls
  `proc_or.contract.observed_step_durations(ctx.lots, ctx.as_of)`), `build_plan_gaps(ctx) -> PlanGaps`, exactly
  as the Semantics section says.
- **Tests:** signed: empty (12 months of zeros, `signed.empty`); consultations excluded and counted; plan line
  without notify month counted; two lots of one tender counted once; earliest board date wins; event in December
  of the previous year not counted; cumulative monotone and equal to the running sum; no signature date anywhere
  with approvals -> `signed.noSignatureDates`; `approved_without_signature`; zone filter drops unlinked plan lines
  and counts them; period set -> axis is the period and plan lines filtered on publish month. Durations: empty ->
  six steps with 0 cases, `durations.empty`; 4 cases -> thin, values listed, no median; 5 cases -> range with
  `method="lower"` (assert exact values on a fixed set); negative excluded and in anomalies; all thin ->
  `durations.allThin`; slowest tie broken by step order. Plan gaps: launch month gap positive when late, zero on
  the same month, negative when early, across a year boundary; missing plan_month counted; overdue not started
  counted on the boundary month (planned month == as_of month is not overdue); only confirmed links used for the
  three linked steps (proposed and unmatched ignored); no confirmed link -> `planGap.empty`; ordering.
- **Done when:** `cd platform && pytest modules/insights -rs` green.

### U5: the route, its access policy and its API tests

- **Module:** `platform/modules/insights/adapters`, `platform/app`
- **Depends on:** U3, U4
- **Files:** `platform/modules/insights/adapters/__init__.py` (new), `platform/modules/insights/adapters/http.py`
  (new), `platform/app/api.py`, `platform/app/access.py`, `platform/app/tests/test_access.py`,
  `platform/app/tests/test_api_rassed_dashboard.py` (new)
- **Change:** `router = APIRouter(tags=["insights"])`, `GET /dashboard/rassed` with query parameters `start`,
  `end`, `zone`, `procedure`, `directorate` (each `str | None`, max length 100), returning `RassedDashboard`;
  `ValueError` from validation -> 422 with the message. Import only `modules.insights.contract`. Add the router
  to the `include_router` loop in `api.py`. In `access.py`, `("GET", "/dashboard/rassed"): READ_TENDERS`. In
  `test_access.py`, add the same entry to `LITERAL_MATRIX` with `_READ` spelled out and add `+ 1` to the sum at
  `:228` with a comment naming the dashboard (keep the hand count: it is the guard against a silent route).
- **Tests (`signed_in_client(app, monkeypatch, ["procurement_officer"])`, synthetic set, `AS_OF` 2026-11-27):**
  200 and `summary.lots == 21`; lot `107` is in the timeline with `days_left == 0` and not expired; lot `108` is
  expired with `overrun_days == 3` and no band; every band has label "simulé"; `simulation.seed == 42` and
  `n_runs == 10000`; `summary.j120_expired` equals the expired row count; `test_response_carries_no_confidential_field`
  (no key named `amount_tnd`, `awardee`, `object`, `estimated_cost_kdt`, `amount` anywhere in the JSON);
  `start=2026-13` -> 422, `start > end` -> 422; `procedure=unset` returns the lots whose nature is empty;
  role `legal_admin` -> 403 and no session -> 401 (also covered by the matrix); the band of a lot is identical
  with and without `zone=unset`; `test_dashboard_on_300_lots_is_fast`: 300 open lots in an `InMemoryRepository`
  (the pattern of `app/tests/test_insights_wiring.py`), one call under 20 seconds (guards against a quadratic
  build; the real cost is the 10 000-draw simulation per open lot).
- **Done when:** `cd platform && lint-imports && pytest app modules/insights -rs` green, then the full `pytest -rs`.

### U6: web foundations: types, query, formatters, scales

- **Module:** `web/`
- **Depends on:** none (the contract is fixed in this plan)
- **Files:** `web/lib/rassed-dashboard.ts` (new), `web/lib/format.ts` (new), `web/lib/chart-scale.ts` (new),
  `web/tests/rassed-dashboard.test.ts` (new), `web/tests/format.test.ts` (new), `web/tests/chart-scale.test.ts` (new)
- **Change:**
  - `rassed-dashboard.ts`: TypeScript types mirroring the contract (`HEADING_KEYS` as a `const` array);
    `parseDashboardQuery(searchParams) -> { query: URLSearchParams; step: PlanGapStepKey; invalid: string[] }`
    (same month regex and 36-month rule as the server; invalid values dropped and reported, never sent);
    `dashboardHref(locale, current, changes)` keeping the other parameters; `headingValues(heading, locale, tStep)`
    turning `*Month` / `*Date` params into formatted strings and `step` into its translated label, integers
    untouched.
  - `format.ts`: `intlLocale(locale)` (`ar` -> `ar-TN`, `fr` -> `fr-TN`), `formatDate`, `formatMonth`,
    `formatNumber`, `formatPercent`, all with `timeZone: "UTC"` for date-only values (so a negative offset never
    shifts a day). Arabic digits stay as ICU gives them for `ar-TN` (Western).
  - `chart-scale.ts`: `dayScale(domainStart, domainEnd, x0, x1, dir)` and `linearScale(min, max, x0, x1, dir)`
    returning `x(value)`; in `rtl` the range is reversed. `monthTicks(start, end)`, `niceMax(n)`,
    `textAnchor(dir, logical: "start"|"end")`.
- **Tests:** query parsing (valid, invalid month, inverted range, unknown step falls back to `launch`, `unset`
  kept); href keeps filters and replaces one key; `test_rtl_earlier_date_is_to_the_right`; ltr the reverse;
  single-day domain does not divide by zero; dates formatted in both locales, `2026-03-01` stays 1 March under a
  `TZ=America/Los_Angeles`-like offset (pass `timeZone` explicitly and assert); no Arabic-Indic digit in `ar`
  output (documents the current decision); heading values formatted.
- **Done when:** `npm run typecheck && npm test` green in the dispatcher's copy of `web/`.

### U7: catalogues, data table and component test setup

- **Module:** `web/`
- **Depends on:** U1 (the test reads `HeadingKey` from `contract.py`), U6 (`HEADING_KEYS`)
- **Files:** `web/messages/fr.json`, `web/messages/ar.json`, `web/vitest.config.ts`,
  `web/components/rassed/data-table.tsx` (new), `web/tests/dashboard-messages.test.ts` (new),
  `web/tests/data-table.test.tsx` (new)
- **Change:**
  - New namespace `charts` in both catalogues (keep every existing key, including `dashboard.inProgress` and
    `dashboard.ofTotal` that the smoke reads): `charts.simulated` (fr "simulé", ar "محاكاة"), `charts.observed`,
    `charts.seeData`, `charts.snapshot` (`{date}`, `{seed}`, `{draws}`), `charts.filters.*` (title, period,
    start, end, zone, procedure, directorate, all, unset, apply, reset, invalid, selected `{selected}` /
    `{total}`, undated `{count}`), `charts.procedure.{ordinary,simplified,framework}`, `charts.steps.*` (the six
    duration steps and the four plan-gap steps), `charts.timeline.*` (title, today, opening, j120, band, bandAfter,
    overrun `{days}`, expiredTag, columns), `charts.signed.*` (title, planned, approved, signed, unitNote,
    consultationsExcluded `{count}`, withoutMonth `{count}`, unlinkedExcluded `{count}`, approvedWithoutSignature
    `{count}`, columns), `charts.durations.*` (title, cases `{count}`, range, anomalies, columns),
    `charts.planGap.*` (title, stepSelector, late, early, onTime, missingPlanned `{count}`, overdueNotStarted
    `{count}`, columns), `charts.watchlist.*` (title, daysLeft `{days}`, overdueBy `{days}`, dialLabel, bands,
    columns), and `charts.headings.<key>` for the 15 keys, with ICU `plural` on every count (Arabic: `zero`,
    `one`, `two`, `few`, `many`, `other`). Exact wording is the implementer's, in French and Arabic.
  - `vitest.config.ts`: include `tests/**/*.test.{ts,tsx}`; nothing else changes.
  - `components/rassed/data-table.tsx` (server component): `DataTable({ id, summary, caption, columns, rows })`
    rendering `<details>` / `<summary>` (native keyboard access) and a `<table>` with `<caption>`,
    `<th scope="col">`, cells given as already formatted strings.
- **Tests:** `dashboard-messages.test.ts`: reads the `HeadingKey` literal from
  `platform/modules/insights/contract.py` (pattern of `tests/rule-facts.test.ts`), asserts it equals U6's
  `HEADING_KEYS`, that every key has `charts.headings.<key>` in both catalogues, and that rendering each key with
  `createTranslator` from `next-intl` and the params of the table above, for counts 0, 1, 2, 3, 11, 100, leaves no
  `{` and contains the number in both locales. `data-table.test.tsx`: `renderToStaticMarkup` gives a `details`
  with a `summary`, a caption, one `tr` per row, header cells with `scope="col"`.
- **Done when:** `npm run typecheck && npm test` green (existing `i18n.test.ts` included).

### U8: offer-validity timeline and watchlist components

- **Module:** `web/`
- **Depends on:** U6, U7
- **Files:** `web/components/rassed/offer-timeline.tsx`, `web/components/rassed/offer-timeline.css`,
  `web/components/rassed/watchlist.tsx`, `web/components/rassed/watchlist.css`,
  `web/tests/offer-timeline.test.tsx`, `web/tests/watchlist.test.tsx` (all new)
- **Change:** server components taking `{ series, locale, t }` (`t` a next-intl translator for `charts`).
  Bars and bands are `<rect>`, labels and ticks `<text>` (the smoke counts them). Signed lines (U9) are
  `<polyline>`.
  Timeline: `<figure data-testid="chart-timeline">`, `<figcaption>` = heading; SVG `role="img"` with
  `aria-labelledby` and a `<desc>`; one row per `rows` item: a bar opening -> J120; band p10 -> p90 drawn in two
  parts (`p10 -> min(p90, j120)` neutral, `after_j120_start -> p90` orange-red `--boundary` with a hatch pattern),
  a p50 tick; expired rows: bar to J120 then an orange-red overrun bar J120 -> today with the text
  "+{days} j" (status never by colour alone); the "today" line; month ticks; all x through `dayScale(..., dir)`;
  text `textAnchor` through the helper. Legend with the simulated label. Rows container scrolls past a fixed
  height. `DataTable` with columns lot, opening, J120, days left, p10, p50, p90 (header suffixed with the
  simulated label), risk. Snapshot line under the chart from `simulation`. Watchlist: `<section
  data-testid="watchlist">`, heading, one `li` per shown row with a 44 px SVG dial (arc filled by
  `dial_fraction`, ticks at `milestones[].fraction`, `aria-label` with days left), band as text and class, next
  milestone date, risk with simulated label; footer "{shown} / {total}".
- **Tests (`renderToStaticMarkup`, real catalogues):** empty series renders the empty heading and no SVG bar;
  bar count == rows; table rows == rows and cells equal the formatted series values; expired row has the overrun
  text and no band; in `ar`, the overrun bar's x is smaller than the J120 x (extends leftwards) and the simulated
  label is Arabic; in `fr`, the reverse; every band has the simulated label in the legend and table header;
  watchlist dial arc for fraction 0 and 1, 12 rows shown of 13.
- **Done when:** `npm run typecheck && npm test` green.

### U9: signed plan-vs-reality and duration-per-step components

- **Module:** `web/`
- **Depends on:** U6, U7
- **Files:** `web/components/rassed/signed-chart.tsx`, `web/components/rassed/signed-chart.css`,
  `web/components/rassed/durations-chart.tsx`, `web/components/rassed/durations-chart.css`,
  `web/tests/signed-chart.test.tsx`, `web/tests/durations-chart.test.tsx` (all new)
- **Change:** signed: `<figure data-testid="chart-signed">`, three cumulative step lines (planned dashed,
  approved, signed) with direct labels at the line ends (not colour only), month axis through the scale with
  `dir`, y from 0 to `niceMax`; notes for consultations excluded, lines without month, unlinked excluded and
  approved without signature (the "finding"); table month by month with monthly and cumulative values and the
  unit note. Durations: `<figure data-testid="chart-durations">`, one row per step: thin -> one dot per value;
  else a range bar p25..p75 with a median tick and min..max whiskers; the case count written on the row; a step
  with 0 cases shows "0" and no mark; anomalies listed under the chart; table per step.
- **Tests:** points drawn == months x 3 polyline vertices; table values equal series; empty series; in `ar` the
  first month is to the right of the last; thin step shows exactly `values.length` dots; 0-case step has no mark
  but shows its count; anomalies listed.
- **Done when:** `npm run typecheck && npm test` green.

### U10: plan-versus-actual component, step selector and filter bar

- **Module:** `web/`
- **Depends on:** U6, U7
- **Files:** `web/components/rassed/plan-gap-chart.tsx`, `web/components/rassed/plan-gap-chart.css`,
  `web/components/rassed/filter-bar.tsx`, `web/components/rassed/filter-bar.css`,
  `web/tests/plan-gap-chart.test.tsx`, `web/tests/filter-bar.test.tsx` (all new)
- **Change:** plan gap: `<figure data-testid="chart-plan-gap">`, a step selector as links (`dashboardHref`,
  `aria-current` on the selected step, keyboard reachable without JS), one horizontal diverging bar per row
  around 0 (late to the reading end, early to the reading start, `dir`-aware), "+N mois" text per bar, notes for
  missing planned and overdue not started; table. Filter bar: a `GET` `<form>` to the same page with month inputs
  `start` / `end`, three `<select>` (all, each option with its count, `unset`), submit, a reset link, the "N of M
  lots" line and the undated note; it keeps the `step` parameter in a hidden input.
- **Tests:** selected step marked `aria-current`; other steps link with filters kept; rows == bars; zero-gap row
  has a visible "0" text; `ar` mirrors late bars to the left; empty step shows its heading; filter bar options
  render counts, `unset` last, selected values pre-selected, hidden `step` present.
- **Done when:** `npm run typecheck && npm test` green.

### U11: the dashboard page

- **Module:** `web/`
- **Depends on:** U6, U7, U8, U9, U10 (and U5 for the end-to-end check)
- **Files:** `web/app/[locale]/(rassed)/rassed/page.tsx`, `web/lib/dashboard.ts`, `web/tests/dashboard.test.ts`,
  `web/tests/rassed-page.test.ts` (new)
- **Change:** the page takes `searchParams` (Next 16 promise, pattern of `alerts/page.tsx:27-30`), parses them,
  calls `apiGet<RassedDashboard>("/dashboard/rassed?" + query)` once, and renders, inside one element carrying
  `data-testid="rassed-dashboard"` that wraps everything: title, filter bar (and an "invalid filter" notice when
  `invalid` is not empty), the ledger (same markup and the same `dashboard.inProgress` / `dashboard.ofTotal`
  texts, values from `summary`), the timeline full width, signed beside durations, plan gap beside the
  watchlist (layout of section 6.1). No `loading.tsx`, no `Suspense` around the charts: streamed content would
  land outside the marker. Keep the `ApiUnavailable` panel. Delete from `lib/dashboard.ts` the figure helpers the
  page no longer uses (`summarize`, `statusCounts`, `pipeline`, `watchlist`, `deadlineGauge`) after checking
  with a search that nothing else imports them, and their tests; keep the constants `lib/alerts.ts` imports.
- **Tests:** `rassed-page.test.ts` (source-text, pattern of `tests/health.test.ts:94-98`): the page calls
  `/dashboard/rassed` and neither `/tenders` nor `/alerts`; imports none of the deleted helpers; contains
  `data-testid="rassed-dashboard"`; no `Suspense` import. `health.test.ts` keeps passing unchanged.
- **Done when:** `npm run typecheck && npm test && npm run build` green.

### U12: the smoke, stronger

- **Module:** `scripts/docker`, `platform/ops_tests`
- **Depends on:** U7 (reads the new catalogue keys); verified end to end after U5 and U11
- **Files:** `scripts/docker/smoke.sh`, `scripts/docker/smoke_pages.py`, `platform/ops_tests/test_smoke.py`
- **Change:** the config also reads `web/messages/ar.json`. Rassed fr texts = the two existing ones plus
  `charts.timeline.title`, `charts.signed.title`, `charts.durations.title`, `charts.planGap.title`,
  `charts.watchlist.title`, `charts.simulated`. New check after the fr Rassed page: `GET /ar/rassed` with the
  user cookie, `follow=False`: status 200 (`PASS ar rassed page status`), the HTML contains `dir="rtl"` and the
  marker holds the Arabic values of the same five titles, the simulated label and `dashboard.inProgress`
  (`PASS ar rassed page rendered with data`). `smoke.sh` expects 11 PASS lines; `test_smoke.py:368` expects 4 web
  calls, all `follow=False`.
  Chart elements, not only titles: add to `smoke_pages.py` a stdlib `HTMLParser` helper
  `marker_inventory(html, testid) -> dict[str, Counter]` that, inside the marker element only (same rules as
  `_MarkerParser`: `script`, `style`, `template` ignored), maps each nested `data-testid` value to the count of
  `svg`, `rect`, `path`, `line`, `polyline`, `circle` and `text` start tags it contains. Both the fr and the ar
  "rendered with data" checks then also require: the nested testids `chart-timeline`, `chart-signed`,
  `chart-durations`, `chart-plan-gap`, `watchlist` all present; `chart-timeline` with at least one `svg`, one
  `rect` and one `text`; `chart-signed` with at least one `svg` and one `polyline` or `path`. On the synthetic set
  these hold (several open lots with an opening date; plan lines with notify months in the as-of year). Nothing
  else in the smoke changes.
- **Tests:** `platform/ops_tests/test_smoke.py::test_marker_inventory_counts_chart_elements_inside_the_marker_only`
  (a hand-written HTML string: SVG elements outside the marker and inside a `template` are not counted, nested
  testids are found, the serialized flight payload `"data-testid":"chart-timeline"` does not count), plus the
  updated call count. `cd platform && pytest ops_tests -rs` green; the `images` job (run by the dispatcher via
  `/dockerize-local`) prints `SMOKE OK`.
- **Done when:** both above.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2, U6 | No dependency; insights, proc_or and web/lib files are disjoint |
| 2 | U3, U4, U7 | U3 and U4 need U1 (U4 also U2), write different new files; U7 needs U1 and U6 and touches only catalogues, vitest config and the data table |
| 3 | U5, U8, U9, U10 | U5 needs U3, U4; U8 to U10 need U6, U7; four disjoint file lists |
| 4 | U11, U12 | U11 needs U8 to U10; U12 needs U7; page files and smoke files are disjoint |

## Test strategy

Three points of truth: the Semantics section of this plan (written from section 6.1 of the specification), the
tests named per unit (written against those sentences, with boundary cases chosen from the spec: the J120 day,
one day past it, the 5-case threshold, empty portfolio, one lot, missing dates, a step with no data), and the
code.

- Python: `cd platform && lint-imports && pytest -rs`. Builders are pure functions of a `DashboardContext`
  built in memory, so every edge case is constructed directly; the loader is tested for one call per source;
  the route is tested on the synthetic set generated at session start (21 lots, `AS_OF` 2026-11-27, J120 day
  and expired lots planted by `synthetic.py`). No test needs AFI data, so none skips; no `afi_data` test is
  added.
- Web: `npm run typecheck && npm test && npm run build` in the dispatcher's copy. Components are rendered with
  `react-dom/server` in the node environment (no jsdom needed: server components, no effects), with the real
  catalogues through `next-intl`'s `createTranslator`.
- Image: `/dockerize-local` runs `smoke.sh`, which now checks the French and the Arabic dashboard in the raw
  server HTML.
- Not deterministic: the visual quality of the charts (spacing, legibility at 60rem). Browser QA with
  `/browser-verify` in both languages after the build, on the synthetic stack and on the pseudonymised demo set
  (`rassed demo-data`, local only).

## Edge cases

- Empty portfolio, or a filter that selects nothing: every series empty with its `*.empty` heading, the ledger at
  0, the filter bar still offering every option.
- Exactly one lot; one tender with several lots (counted once in tender-level series).
- A lot on its J120 day (not expired, overrun 0), one day after (expired, overrun 1), a band ending on J120 (no
  orange-red part), a band starting after J120 (all orange-red).
- An open lot with no opening date (counted aside), an opening date in the future (bar drawn, J120 ahead).
- A step with 0, 4 and 5 finished cases; a negative duration (excluded, listed).
- No signature date anywhere (the finding heading), a plan line without notify month, consultations.
- No confirmed plan link (three plan-gap steps empty, launch step still filled from the tracking table).
- Planned month equal to the current month (not yet overdue); a gap across a year boundary.
- Filter values with Arabic text or spaces (URL-encoded by `URLSearchParams`); an unknown value; `unset`.
- A few hundred lots: one simulation, one route call, timeline rows in a scrolling container, the watchlist
  capped at 12 shown.

## Project rules

- **Numbers from code.** Every figure, percentile and heading choice is computed in `insights` or `proc_or` and
  tested; the page formats and draws. No model is called by the route or the page.
- **Humans decide.** The dashboard is read-only; no action, no button that writes.
- **Data protection.** No model call. The response carries no amount, awardee, estimate, title or bidder
  (test). Pseudonymised demo data is used only locally for QA.
- **Simulated labelled.** Rule 4 above, in both languages.
- **Citations.** Not touched: no legal statement on this page beyond the existing footer.
- **Languages.** French and Arabic catalogues, parity test, Arabic plural forms, RTL axes, locale dates with
  Western digits as the existing i18n gives them.
- **Module boundaries.** `insights` reads `proc_contracts.contract` and `proc_or.contract` only; the adapter
  reads `insights.contract` only; `lint-imports` in every Python unit's Done when.

## Interaction surface

- **Contract functions changed:** `insights.contract.expiry_watchlist`, `portfolio_status`, `bottlenecks`,
  `plan_vs_reality` change signature (they raised before). Searched consumers: only `insights/tests/test_contract.py`
  and the module's own service; the worker uses `CAPTURED_EVENTS`, `capture`, `rebuild_recent_summaries`
  (`app/worker.py:17,39,97`), untouched. `proc_or.contract` gains one function; nothing changes for its other
  callers.
- **Routes:** one new `GET /dashboard/rassed`; `POLICY` and `LITERAL_MATRIX` updated together. Its parametrised
  access tests call it with no query: it must answer 200 on the synthetic set.
- **Schema:** none. No table, no migration.
- **Roles:** `READ_TENDERS`. `legal_admin` and `super_admin` get 403 from the API; the web shell lets
  `legal_admin` into the Rassed area (`web/lib/access.ts`), where the page shows the existing "unavailable"
  panel, as it does today with `/tenders`.
- **Events and jobs:** none. The dashboard reads on demand; the nightly insights job is unchanged.
- **Screens:** `/[locale]/rassed` only, both languages. The alerts register (`/rassed/alerts`) keeps its own
  data. `web/lib/dashboard.ts` constants stay for `lib/alerts.ts`. The landing page's `OfferDial` is untouched.
- **Smoke and CI:** `smoke.sh`, `smoke_pages.py`, `ops_tests/test_smoke.py` change together (U12).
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
- Settled 5: `test_access.py:228` keeps its hand sum and U5 adds `+ 1` (confirmed by the decision-maker);
  deriving it from `POLICY` would remove the guard against an unnoticed route.
- Performance: one 10 000-draw simulation per open lot per page load. The 300-lot test bounds it at 20 s on CI;
  if real use is slow, lower `n_runs` for the dashboard only after the decision-maker accepts a band that may
  differ slightly from the tender file.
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
   the counts and headings change; reset), the step selector, the mirrored axes in Arabic.
5. Regression signal after merge: the smoke's Arabic check, a 4xx/5xx on `/dashboard/rassed` (the page shows
   "unavailable"), or a heading test failing on a new key.

## Out of scope

- The pending-drafts panel of the section 6.1 layout (trust gate), the scenario variant and before/after timeline
  (R1-19, #75), the tender file (#53).
- Phase 2 charts (R2-07), exports, a Monte Carlo cache.
- Changing the alerts register or the landing page dial.

## Design review

To be filled after the Codex audit and red team (`gpt-6.1-sol`, effort `max`).
