import type { AppLocale } from "@/i18n/routing";
import { formatDate, formatMonth } from "@/lib/format";

/** Mirror of the insights contract (platform/modules/insights/contract.py). Dates are ISO strings. */

export const HEADING_KEYS = [
  "timeline.empty",
  "timeline.onlyUndated",
  "timeline.expired",
  "timeline.atRisk",
  "timeline.allWithin",
  "timeline.noneExpired",
  "signed.empty",
  "signed.noTrackedLots",
  "signed.noSignatureDates",
  "signed.progress",
  "durations.empty",
  "durations.allThin",
  "durations.slowest",
  "planGap.empty",
  "planGap.late",
  "planGap.noneLate",
  "watchlist.empty",
  "watchlist.onlyUndated",
  "watchlist.count",
  "committeeLoad.empty",
  "committeeLoad.full",
  "committeeLoad.room",
  "penalties.empty",
  "penalties.capped",
  "penalties.uncapped",
  "budget.empty",
  "budget.progress",
  "zones.empty",
  "zones.progress",
] as const;
export type HeadingKey = (typeof HEADING_KEYS)[number];

export const PLAN_GAP_STEPS = ["launch", "open_offers", "purchasing_commission", "send_to_markets_commission"] as const;
export type PlanGapStepKey = (typeof PLAN_GAP_STEPS)[number];

export type Heading = { key: HeadingKey; params: Record<string, number | string> };
export type FilterOption = { value: string; count: number };
export type DateSpan = { start: string; end: string };
export type RiskStatus = "computed" | "expired" | "simulation_failed" | "restricted";
export type RiskAccess = "full" | "restricted";

export type DashboardFilters = {
  start: string | null;
  end: string | null;
  zone: string | null;
  procedure: string | null;
  directorate: string | null;
};
export type AppliedFilters = DashboardFilters & {
  lots_total: number;
  lots_selected: number;
  undated_excluded: number;
};
export type FilterOptions = { zones: FilterOption[]; procedures: FilterOption[]; directorates: FilterOption[] };

export type UndatedLot = {
  lot_id: string;
  n: number;
  lot_index: number | null;
  reference: string | null;
  status: string;
  reason: "missing_dates";
};

export type Summary = {
  lots: number;
  in_progress: number;
  under_evaluation: number;
  alerts: number;
  urgent: number;
  j120_expired: number;
  missing_dates: number;
  risk_not_computed: number | null;
};

export type Band = {
  p10: string;
  p50: string;
  p90: string;
  before_j120: DateSpan | null;
  after_j120: DateSpan | null;
  label: "simulé";
};
export type TimelineRow = {
  lot_id: string;
  n: number;
  lot_index: number | null;
  reference: string | null;
  status: string;
  opening: string;
  j120: string;
  days_left: number;
  expired: boolean;
  overrun_days: number;
  risk_status: RiskStatus;
  band: Band | null;
  risk: number | null;
  risk_display: string | null;
};
export type OfferTimeline = {
  rows: TimelineRow[];
  undated: UndatedLot[];
  today: string;
  domain_start: string | null;
  domain_end: string | null;
  heading: Heading;
};

export type MonthPoint = {
  month: string;
  planned: number;
  approved: number;
  signed: number;
  planned_cum: number;
  approved_cum: number;
  signed_cum: number;
};
export type SignedSeries = {
  months: MonthPoint[];
  reference_month: string;
  consultations_excluded: number;
  plan_lines_without_month: number;
  plan_lines_unlinked_excluded: number;
  plan_lines_without_publish_month: number;
  approved_without_signature: number;
  heading: Heading;
};

export type StepDuration = {
  step: string;
  cases: number;
  thin: boolean;
  values: number[];
  median: number | null;
  p25: number | null;
  p75: number | null;
  min: number | null;
  max: number | null;
};
export type DurationAnomaly = { n: number; step: string; days: number };
export type StepDurations = {
  steps: StepDuration[];
  anomalies: DurationAnomaly[];
  thin_threshold: number;
  heading: Heading;
};

export type PlanGapRow = {
  n: number;
  planned_month: string | null;
  actual_month: string | null;
  months_late: number | null;
  reason: "no_planned_month" | "not_started" | null;
};
export type PlanGapStep = {
  step: PlanGapStepKey;
  source: "tracking" | "plan_link";
  rows: PlanGapRow[];
  missing_planned: number;
  missing_actual: number;
  overdue_not_started: number;
  heading: Heading;
};
export type PlanGaps = { default_step: "launch"; steps: PlanGapStep[] };

export type DialMarkKey = "j60" | "j120_minus_45" | "j90" | "j120";
export type DialMark = { key: DialMarkKey; date: string | null; fraction: number | null };
export type WatchBand = "safe" | "watch" | "critical" | "expired" | "unknown";
export type WatchRow = {
  lot_id: string;
  n: number;
  lot_index: number | null;
  reference: string | null;
  status: string;
  opening: string;
  j120: string;
  days_left: number;
  overrun_days: number;
  elapsed_days: number;
  window_days: number;
  dial_fraction: number;
  band: WatchBand;
  milestones: DialMark[];
  next_milestone: DialMark | null;
  risk_status: RiskStatus;
  risk: number | null;
  risk_display: string | null;
  risk_label: string | null;
  blocking_step: string | null;
};
export type Watchlist = {
  rows: WatchRow[];
  undated: UndatedLot[];
  total: number;
  shown: number;
  heading: Heading;
};

export type SimulationSnapshot = {
  label: "simulé";
  as_of: string;
  seed: number;
  n_runs: number;
  thin_steps: string[];
  lots_simulated: number;
};

export type RassedDashboard = {
  as_of: string;
  risk_access: RiskAccess;
  filters: AppliedFilters;
  options: FilterOptions;
  summary: Summary;
  timeline: OfferTimeline;
  signed: SignedSeries;
  durations: StepDurations;
  plan_gaps: PlanGaps;
  watchlist: Watchlist;
  simulation: SimulationSnapshot | null;
};

// ---------------------------------------------------------------- query

export type RawParams = URLSearchParams | Record<string, string | string[] | undefined>;

export type DashboardQuery = { query: URLSearchParams; step: PlanGapStepKey; invalid: string[] };

const MONTH = /^\d{4}-(0[1-9]|1[0-2])$/;
const MAX_LENGTH = 100;
const MAX_SPAN_MONTHS = 36;
const VALUE_FILTERS = ["zone", "procedure", "directorate"] as const;

function first(raw: RawParams, key: string): string | undefined {
  if (raw instanceof URLSearchParams) return raw.get(key) ?? undefined;
  const value = raw[key];
  return Array.isArray(value) ? value[0] : value;
}

function monthIndex(month: string): number {
  return Number(month.slice(0, 4)) * 12 + Number(month.slice(5, 7)) - 1;
}

/**
 * Reads the dashboard filters from the page's search parameters with the server's rules. A value that
 * would be refused (bad month, inverted or longer than 36 months, too long) is dropped and named in
 * `invalid`; only valid values reach `query`. `step` is a page choice, never sent to the server.
 */
export function parseDashboardQuery(raw: RawParams): DashboardQuery {
  const query = new URLSearchParams();
  const invalid: string[] = [];

  const months: Record<"start" | "end", string | null> = { start: null, end: null };
  for (const key of ["start", "end"] as const) {
    const value = first(raw, key);
    if (!value) continue;
    if (value.length > MAX_LENGTH || !MONTH.test(value)) invalid.push(key);
    else months[key] = value;
  }
  if (months.start && months.end) {
    const span = monthIndex(months.end) - monthIndex(months.start) + 1;
    if (span < 1 || span > MAX_SPAN_MONTHS) {
      invalid.push("range");
      months.start = null;
      months.end = null;
    }
  }
  if (months.start) query.set("start", months.start);
  if (months.end) query.set("end", months.end);

  for (const key of VALUE_FILTERS) {
    const value = first(raw, key);
    if (!value) continue;
    if (value.length > MAX_LENGTH) invalid.push(key);
    else query.set(key, value);
  }

  let step: PlanGapStepKey = "launch";
  const rawStep = first(raw, "step");
  if (rawStep) {
    if ((PLAN_GAP_STEPS as readonly string[]).includes(rawStep)) step = rawStep as PlanGapStepKey;
    else invalid.push("step");
  }
  return { query, step, invalid };
}

/**
 * The dashboard link for a locale, keeping the current parameters and applying `changes`
 * (a null or empty value removes the key).
 */
export function dashboardHref(locale: AppLocale, current: RawParams, changes: Record<string, string | null>): string {
  const params = new URLSearchParams();
  const keys =
    current instanceof URLSearchParams ? Array.from(new Set(current.keys())) : Object.keys(current);
  for (const key of keys) {
    const value = first(current, key);
    if (value) params.set(key, value);
  }
  for (const [key, value] of Object.entries(changes)) {
    if (value) params.set(key, value);
    else params.delete(key);
  }
  const qs = params.toString();
  return `/${locale}/rassed${qs ? `?${qs}` : ""}`;
}

// ---------------------------------------------------------------- headings

/**
 * The values to fill a heading template with. Integers stay numbers (ICU picks the plural form on the
 * number and formats it in the locale itself: formatting first breaks counts of 1000 and more);
 * `*Month` and `*Date` params are formatted by locale; `step` is translated.
 */
export function headingValues(
  heading: Heading,
  locale: AppLocale,
  tStep: (step: string) => string,
): Record<string, number | string> {
  const out: Record<string, number | string> = {};
  for (const [name, value] of Object.entries(heading.params)) {
    if (typeof value === "number") out[name] = value;
    else if (name.endsWith("Month")) out[name] = formatMonth(value, locale);
    else if (name.endsWith("Date")) out[name] = formatDate(value, locale);
    else if (name === "step") out[name] = tStep(value);
    else out[name] = value;
  }
  return out;
}
