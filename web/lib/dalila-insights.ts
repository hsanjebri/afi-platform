import type { AppLocale } from "@/i18n/routing";
import { formatPercent } from "@/lib/format";

/**
 * Mirror of the Dalila dashboard contract (platform/modules/insights/contract.py, `DalilaDashboard`) and the
 * pure helpers of the screen. Every number is computed by the platform; nothing here counts, sums or estimates.
 *
 * Only released cells exist (at least `min_sessions` distinct sessions on that day). A cell that is absent is
 * either held back or empty and the two must look the same, so the screen says "not shown", never 0.
 */

export const NOT_SHOWN = "not_shown" as const;
export type NotShown = typeof NOT_SHOWN;

/** The coded bands of the requested surface (platform/modules/dalila_conversation/contract.py, `AreaBand`). */
export const AREA_BANDS = ["lt_1000", "1000_4999", "5000_19999", "20000_99999", "ge_100000", "unknown"] as const;
export type AreaBand = (typeof AREA_BANDS)[number];

/** The longest window the API accepts (days, both ends counted). */
export const MAX_WINDOW_DAYS = 366;

export type DalilaCell = { day: string; value: string; n_events: number; n_sessions: number };

export type DemandSupplyRow = {
  zone_code: number;
  zone_name_fr: string | null;
  zone_name_ar: string | null;
  supply_lots: number;
  supply_area_m2: number;
  supply_area_missing: number;
  demand_searches: number | null;
  released_days: number;
};
export type DemandSupply = { supply_basis: "all_lots_state_uninterpreted"; rows: DemandSupplyRow[] };
export type UnmetDemand = {
  daily_total: DalilaCell[];
  by_zone: DalilaCell[];
  by_governorate: DalilaCell[];
  by_area_band: DalilaCell[];
  by_outcome: DalilaCell[];
};
export type SectorLabel = { code: string; label_fr: string; label_ar: string };
export type SectorTrends = { basis: "sector"; sector_captured: boolean; labels: SectorLabel[]; cells: DalilaCell[] };
export type GovernorateTrends = { basis: "governorate"; cells: DalilaCell[] };
export type UnansweredDay = { day: string; unanswered: number | null; turns: number | null; rate: number | null };
export type Unanswered = { by_outcome: DalilaCell[]; days: UnansweredDay[] };
export type DalilaDashboard = {
  day_from: string;
  day_to: string;
  min_sessions: number;
  demand_supply: DemandSupply;
  unmet_demand: UnmetDemand;
  sector_trends: SectorTrends;
  governorate_trends: GovernorateTrends;
  unanswered: Unanswered;
};

export function isNotShown(cell: DalilaCell | NotShown): cell is NotShown {
  return cell === NOT_SHOWN;
}

/** The ISO days from `from` to `to`, both included; empty for a reversed or over-long window. */
export function windowDays(from: string, to: string): string[] {
  const start = Date.parse(`${from}T00:00:00Z`);
  const end = Date.parse(`${to}T00:00:00Z`);
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) return [];
  const count = Math.round((end - start) / 86_400_000) + 1;
  if (count > MAX_WINDOW_DAYS) return [];
  return Array.from({ length: count }, (_, i) => new Date(start + i * 86_400_000).toISOString().slice(0, 10));
}

/** The days that hold at least one released cell, in order. Days with none are not listed at all. */
export function daysWithCells(cells: readonly DalilaCell[]): string[] {
  return [...new Set(cells.map((cell) => cell.day))].sort();
}

/** The distinct values of the cells, in code order (numbers as numbers, texts as texts). */
export function valuesOf(cells: readonly DalilaCell[]): string[] {
  return [...new Set(cells.map((cell) => cell.value))].sort((a, b) => {
    const na = Number(a);
    const nb = Number(b);
    return Number.isNaN(na) || Number.isNaN(nb) ? a.localeCompare(b) : na - nb;
  });
}

/**
 * One row per value, one column per day. A (value, day) pair with no released cell is NOT_SHOWN: a held
 * cell and an empty one are indistinguishable by design, and neither may ever be drawn as 0.
 */
export function fillGrid(
  cells: readonly DalilaCell[],
  days: readonly string[],
  values: readonly string[],
): (DalilaCell | NotShown)[][] {
  const index = new Map(cells.map((cell) => [`${cell.value}|${cell.day}`, cell]));
  return values.map((value) => days.map((day) => index.get(`${value}|${day}`) ?? NOT_SHOWN));
}

/** A rate as a percentage; null (a cell was held back) is NOT_SHOWN, never 0 %. */
export function formatRate(rate: number | null, locale: AppLocale): string | NotShown {
  return rate === null ? NOT_SHOWN : formatPercent(rate, locale);
}

/** The message key (under `dalilaInsights.bands`) of a surface band; an unexpected code reads as unknown. */
export function bandLabelKey(band: string): string {
  return `bands.${(AREA_BANDS as readonly string[]).includes(band) ? band : "unknown"}`;
}

/**
 * Zones in display order: the widest gap first. The gap is released searches per lot of supply; a zone with
 * demand and no lot comes first, and a zone with no released demand comes last (its demand is not shown, so
 * it cannot be ranked). Ties keep the zone-code order. Only an order: no figure is made here.
 */
export function sortZonesByGap(rows: readonly DemandSupplyRow[]): DemandSupplyRow[] {
  const gap = (row: DemandSupplyRow): number =>
    row.demand_searches === null
      ? Number.NEGATIVE_INFINITY
      : row.supply_lots === 0
        ? Number.POSITIVE_INFINITY
        : row.demand_searches / row.supply_lots;
  return [...rows].sort((a, b) => {
    const ga = gap(a);
    const gb = gap(b);
    if (ga === gb) return a.zone_code - b.zone_code;
    return ga > gb ? -1 : 1;
  });
}

/** The zone name in the reader's language: the recorded one, else a code-written label. */
export function zoneLabel(row: DemandSupplyRow, locale: AppLocale, fallback: (code: number) => string): string {
  const name = locale === "ar" ? row.zone_name_ar : row.zone_name_fr;
  return name?.trim() ? name : fallback(row.zone_code);
}

/** `start` / `end` of the page query, kept only when they are ISO days; anything else is dropped (API default). */
export function parseWindowQuery(raw: Record<string, string | string[] | undefined>): URLSearchParams {
  const query = new URLSearchParams();
  for (const key of ["start", "end"] as const) {
    const value = Array.isArray(raw[key]) ? raw[key][0] : raw[key];
    if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(`${value}T00:00:00Z`)))
      query.set(key, value);
  }
  return query;
}
