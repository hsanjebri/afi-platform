import { forecastRange, isIsoDate, type ForecastRange } from "@/lib/rassed-forecast";

/**
 * Mirror of the "ask the data" payload of the insights contract (AskAnswer, platform/modules/insights/contract.py).
 * Every number comes from the platform; the screen prints fields and never builds a figure. A status other than
 * "answered" carries no value, no lots and no forecast, and the validator refuses a payload that does.
 */

export const ASK_MAX = 500;

/**
 * Whether the dashboard shows "Interroger les données". The Director General's dashboard leaves it out (decision of
 * the team, 2026-11-29): the DG reads the figures and the briefing; the other roles keep the box.
 */
export function showsAskData(roles: readonly string[]): boolean {
  return !roles.includes("director_general");
}

export const METRIC_IDS = ["late_tenders", "open_tenders", "near_j120_lots", "avg_evaluation_days", "completion_forecast"] as const;
export type MetricId = (typeof METRIC_IDS)[number];
export const FILTER_NAMES = ["governorate", "zone", "procedure", "step", "period"] as const;
export type FilterName = (typeof FILTER_NAMES)[number];
export const STAGE_STEPS = ["published", "opened", "under_evaluation", "evaluated", "at_commission", "approved_waiting_signature"] as const;
export type StageStep = (typeof STAGE_STEPS)[number];
export const ASK_STATUSES = [
  "answered",
  "no_data",
  "out_of_scope",
  "not_understood",
  "unknown_place",
  "ambiguous",
  "unsupported_filter",
  "restricted",
] as const;
export type AskStatus = (typeof ASK_STATUSES)[number];

export type GovernorateRef = { code: number; fr: string; ar: string };

export type MetricInfo = {
  id: MetricId;
  name_fr: string;
  name_ar: string;
  definition_fr: string;
  definition_ar: string;
  unit_fr: string;
  unit_ar: string;
  filters: FilterName[];
  risk: boolean;
};

export type ZoneRef = {
  zone: string;
  governorate: GovernorateRef | null;
  governorate_text: string | null;
};

export type AskFilters = {
  governorate: GovernorateRef | null;
  zone: ZoneRef | null;
  procedure: string | null;
  step: StageStep | null;
  start: string | null;
  end: string | null;
};

export type AskAnswer = {
  status: AskStatus;
  as_of: string;
  metric: MetricInfo | null;
  filters: AskFilters;
  value: number | null;
  lots: number | null;
  forecast: ForecastRange | null;
  label: string | null;
  unknown_terms: string[];
  candidates: string[];
  available_metrics: MetricInfo[];
  governorates: GovernorateRef[];
};

class Malformed extends Error {}

type Obj = Record<string, unknown>;

function obj(value: unknown, what: string): Obj {
  if (typeof value !== "object" || value === null || Array.isArray(value)) throw new Malformed(what);
  return value as Obj;
}
function list(value: unknown, what: string): unknown[] {
  if (!Array.isArray(value)) throw new Malformed(what);
  return value;
}
function str(value: unknown, what: string): string {
  if (typeof value !== "string") throw new Malformed(what);
  return value;
}
function nullableStr(value: unknown, what: string): string | null {
  return value === null || value === undefined ? null : str(value, what);
}
function strings(value: unknown, what: string): string[] {
  return list(value ?? [], what).map((item) => str(item, what));
}
function count(value: unknown, what: string): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < 0) throw new Malformed(what);
  return value;
}
function bool(value: unknown, what: string): boolean {
  if (typeof value !== "boolean") throw new Malformed(what);
  return value;
}
function oneOf<T extends string>(value: unknown, allowed: readonly T[], what: string): T {
  if (typeof value !== "string" || !(allowed as readonly string[]).includes(value)) throw new Malformed(what);
  return value as T;
}
function month(value: unknown, what: string): string | null {
  if (value === null || value === undefined) return null;
  if (typeof value !== "string" || !/^\d{4}-(0[1-9]|1[0-2])$/.test(value)) throw new Malformed(what);
  return value;
}

function governorate(value: unknown, what: string): GovernorateRef {
  const g = obj(value, what);
  return { code: count(g.code, `${what}.code`), fr: str(g.fr, `${what}.fr`), ar: str(g.ar, `${what}.ar`) };
}

function metric(value: unknown, what: string): MetricInfo {
  const m = obj(value, what);
  return {
    id: oneOf(m.id, METRIC_IDS, `${what}.id`),
    name_fr: str(m.name_fr, `${what}.name_fr`),
    name_ar: str(m.name_ar, `${what}.name_ar`),
    definition_fr: str(m.definition_fr, `${what}.definition_fr`),
    definition_ar: str(m.definition_ar, `${what}.definition_ar`),
    unit_fr: str(m.unit_fr, `${what}.unit_fr`),
    unit_ar: str(m.unit_ar, `${what}.unit_ar`),
    filters: list(m.filters, `${what}.filters`).map((f) => oneOf(f, FILTER_NAMES, `${what}.filters`)),
    risk: bool(m.risk, `${what}.risk`),
  };
}

function zoneRef(value: unknown): ZoneRef {
  const z = obj(value, "filters.zone");
  return {
    zone: str(z.zone, "filters.zone.zone"),
    governorate: z.governorate === null || z.governorate === undefined ? null : governorate(z.governorate, "filters.zone.governorate"),
    governorate_text: nullableStr(z.governorate_text, "filters.zone.governorate_text"),
  };
}

function filters(value: unknown): AskFilters {
  const f = obj(value ?? {}, "filters");
  return {
    governorate: f.governorate === null || f.governorate === undefined ? null : governorate(f.governorate, "filters.governorate"),
    zone: f.zone === null || f.zone === undefined ? null : zoneRef(f.zone),
    procedure: nullableStr(f.procedure, "filters.procedure"),
    step: f.step === null || f.step === undefined ? null : oneOf(f.step, STAGE_STEPS, "filters.step"),
    start: month(f.start, "filters.start"),
    end: month(f.end, "filters.end"),
  };
}

function nullableNumber(value: unknown, what: string): number | null {
  if (value === null || value === undefined) return null;
  if (typeof value !== "number" || !Number.isFinite(value)) throw new Malformed(what);
  return value;
}

/**
 * The ask answer, or null when it is not the shape the contract promises (unknown status or metric id, non-ISO
 * date, a number on a status that must carry none). The screen then says the service is unavailable.
 */
export function parseAskAnswer(raw: unknown): AskAnswer | null {
  try {
    const root = obj(raw, "payload");
    const status = oneOf(root.status, ASK_STATUSES, "status");
    if (!isIsoDate(root.as_of)) throw new Malformed("as_of");
    const value = nullableNumber(root.value, "value");
    const lots = root.lots === null || root.lots === undefined ? null : count(root.lots, "lots");
    const forecast = root.forecast === null || root.forecast === undefined ? null : forecastRange(root.forecast);
    const answerMetric = root.metric === null || root.metric === undefined ? null : metric(root.metric, "metric");
    if (status === "answered") {
      if (answerMetric === null) throw new Malformed("metric");
      if (value === null && forecast === null) throw new Malformed("value");
    } else if (value !== null || lots !== null || forecast !== null) {
      throw new Malformed("number without answer");
    }
    return {
      status,
      as_of: root.as_of,
      metric: answerMetric,
      filters: filters(root.filters),
      value,
      lots,
      forecast,
      label: nullableStr(root.label, "label"),
      unknown_terms: strings(root.unknown_terms, "unknown_terms"),
      candidates: strings(root.candidates, "candidates"),
      available_metrics: list(root.available_metrics, "available_metrics").map((m) => metric(m, "available_metrics")),
      governorates: list(root.governorates ?? [], "governorates").map((g) => governorate(g, "governorates")),
    };
  } catch (error) {
    if (error instanceof Malformed) return null;
    throw error;
  }
}

/** The question trimmed, or why it cannot be sent. Length counts characters as the platform does (code points). */
export function cleanAskQuestion(raw: unknown): string | "empty" | "too_long" {
  const text = typeof raw === "string" ? raw.trim() : "";
  if (text === "") return "empty";
  if ([...text].length > ASK_MAX) return "too_long";
  return text;
}

/** Name, definition and unit of a metric in the reader's language. */
export function metricText(info: MetricInfo, locale: string): { name: string; definition: string; unit: string } {
  return locale === "ar"
    ? { name: info.name_ar, definition: info.definition_ar, unit: info.unit_ar }
    : { name: info.name_fr, definition: info.definition_fr, unit: info.unit_fr };
}
