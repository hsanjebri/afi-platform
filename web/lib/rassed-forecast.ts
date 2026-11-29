import type { AppliedFilters, RiskAccess } from "@/lib/rassed-dashboard";

/**
 * Mirror of the completion forecast payload of the insights contract (ZoneForecasts, platform/modules/insights/contract.py).
 * Every date and count comes from the platform; nothing is computed, rounded or guessed here. Dates stay ISO strings.
 */

export const FORECAST_SKIPS = ["not_open", "expired", "missing_dates", "out_of_order", "inconsistent", "simulation_error"] as const;
export type ForecastSkip = (typeof FORECAST_SKIPS)[number];

export type ForecastRange = {
  lots: number;
  forecast_lots: number;
  not_forecast: Partial<Record<ForecastSkip, number>>;
  p10: string | null;
  p50: string | null;
  p90: string | null;
  simulated: boolean;
  label: string | null;
  thin_steps: string[];
};

export type ZoneForecast = {
  governorate: string | null;
  zone: string;
  lots: number;
  open_lots: number;
  forecast: ForecastRange;
};

export type ZoneForecasts = {
  as_of: string;
  risk_access: RiskAccess;
  zones: ZoneForecast[];
  applied: AppliedFilters;
  n_runs: number | null;
  seed: number | null;
  thin_threshold: number | null;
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
function count(value: unknown, what: string): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < 0) throw new Malformed(what);
  return value;
}
function nullableCount(value: unknown, what: string): number | null {
  return value === null || value === undefined ? null : count(value, what);
}
function bool(value: unknown, what: string): boolean {
  if (typeof value !== "boolean") throw new Malformed(what);
  return value;
}

/** A real calendar day written YYYY-MM-DD. */
export function isIsoDate(value: unknown): value is string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value;
}
function isoDate(value: unknown, what: string): string {
  if (!isIsoDate(value)) throw new Malformed(what);
  return value;
}
function nullableIsoDate(value: unknown, what: string): string | null {
  return value === null || value === undefined ? null : isoDate(value, what);
}

/** A forecast range; also used by the ask answer. A range without a forecast lot carries no date. */
export function forecastRange(value: unknown, what = "forecast"): ForecastRange {
  const r = obj(value, what);
  const skips = obj(r.not_forecast ?? {}, `${what}.not_forecast`);
  const notForecast: Partial<Record<ForecastSkip, number>> = {};
  for (const [reason, n] of Object.entries(skips)) {
    if (!(FORECAST_SKIPS as readonly string[]).includes(reason)) throw new Malformed(`${what}.not_forecast.${reason}`);
    notForecast[reason as ForecastSkip] = count(n, `${what}.not_forecast.${reason}`);
  }
  const range: ForecastRange = {
    lots: count(r.lots, `${what}.lots`),
    forecast_lots: count(r.forecast_lots, `${what}.forecast_lots`),
    not_forecast: notForecast,
    p10: nullableIsoDate(r.p10, `${what}.p10`),
    p50: nullableIsoDate(r.p50, `${what}.p50`),
    p90: nullableIsoDate(r.p90, `${what}.p90`),
    simulated: bool(r.simulated, `${what}.simulated`),
    label: nullableStr(r.label, `${what}.label`),
    thin_steps: list(r.thin_steps ?? [], `${what}.thin_steps`).map((s) => str(s, `${what}.thin_steps`)),
  };
  if (range.forecast_lots === 0 && (range.p10 !== null || range.p50 !== null || range.p90 !== null)) throw new Malformed(`${what}.dates`);
  if (range.forecast_lots > 0 && (range.p10 === null || range.p50 === null || range.p90 === null)) throw new Malformed(`${what}.dates`);
  if (range.simulated && range.label === null) throw new Malformed(`${what}.label`);
  return range;
}

function zoneForecast(value: unknown): ZoneForecast {
  const z = obj(value, "zone");
  return {
    governorate: nullableStr(z.governorate, "zone.governorate"),
    zone: str(z.zone, "zone.zone"),
    lots: count(z.lots, "zone.lots"),
    open_lots: count(z.open_lots, "zone.open_lots"),
    forecast: forecastRange(z.forecast, "zone.forecast"),
  };
}

/**
 * The forecast payload, or null when it is not the shape the contract promises: the screen then says the
 * forecast is unavailable instead of drawing a wrong date. A restricted reader gets no zone, hence no date.
 */
export function parseForecast(raw: unknown): ZoneForecasts | null {
  try {
    const root = obj(raw, "payload");
    const access = str(root.risk_access, "risk_access");
    if (access !== "full" && access !== "restricted") throw new Malformed("risk_access");
    const zones = list(root.zones, "zones").map(zoneForecast);
    if (access === "restricted" && zones.length > 0) throw new Malformed("zones");
    return {
      as_of: isoDate(root.as_of, "as_of"),
      risk_access: access,
      zones,
      applied: obj(root.applied, "applied") as unknown as AppliedFilters,
      n_runs: nullableCount(root.n_runs, "n_runs"),
      seed: nullableCount(root.seed, "seed"),
      thin_threshold: nullableCount(root.thin_threshold, "thin_threshold"),
    };
  } catch (error) {
    if (error instanceof Malformed) return null;
    throw error;
  }
}
