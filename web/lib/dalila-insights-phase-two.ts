import type { AppLocale } from "@/i18n/routing";
import { formatPercent } from "@/lib/format";

/**
 * Mirror of the Dalila phase 2 contract (platform/modules/insights/contract.py, `DalilaPhaseTwoPayload`) and the pure
 * helpers of the four views. Every number is computed by the platform: the continuation rate arrives ready, nothing
 * here counts, sums or estimates. Only released cells exist; an absent cell reads "non publié", never 0.
 */

/** The funnel steps in order (platform/modules/dalila_conversation/contract.py, `Step`). */
export const JOURNEY_STEPS = ["governorate", "sector", "zone", "area", "ranked", "done"] as const;
export type JourneyStepCode = (typeof JOURNEY_STEPS)[number];
/** The closed set of arrival channels (`Channel`); the screen never shows a raw string from a visitor. */
export const CHANNELS = ["web", "widget", "mobile", "unknown"] as const;
export type ChannelCode = (typeof CHANNELS)[number];
export const LANGUAGES = ["fr", "ar"] as const;
export type LanguageCode = (typeof LANGUAGES)[number];

export type ViewStatus = "ok" | "not_collected";
export type JourneyStep = {
  step: JourneyStepCode;
  day: string;
  n_events: number;
  n_sessions: number;
  continuation: number | null;
};
export type LanguageCell = { language: LanguageCode; day: string; n_events: number; n_sessions: number };
export type ChannelCell = { channel: ChannelCode; day: string; n_events: number; n_sessions: number };
export type ChannelView = { status: ViewStatus; cells: ChannelCell[] };
export type IncentiveView = { status: ViewStatus; cells: { day: string; value: string; n_events: number; n_sessions: number }[] };
export type DalilaPhaseTwo = {
  day_from: string;
  day_to: string;
  min_sessions: number;
  journey: JourneyStep[];
  language: LanguageCell[];
  channel: ChannelView;
  incentives: IncentiveView;
};

/** A table of one row per code and one column per day: `null` is an unreleased cell, never a zero. */
export type DayGrid<T> = { days: string[]; rows: { code: string; cells: (T | null)[] }[] };

/** Group cells by code and day. Rows follow `order`; codes outside `order` are dropped (never shown raw). */
export function gridOf<T extends { day: string }>(
  cells: readonly T[],
  codeOf: (cell: T) => string,
  order: readonly string[],
): DayGrid<T> {
  const kept = cells.filter((cell) => order.includes(codeOf(cell)));
  const days = [...new Set(kept.map((cell) => cell.day))].sort();
  const index = new Map(kept.map((cell) => [`${codeOf(cell)}|${cell.day}`, cell]));
  const present = order.filter((code) => kept.some((cell) => codeOf(cell) === code));
  return {
    days,
    rows: present.map((code) => ({ code, cells: days.map((day) => index.get(`${code}|${day}`) ?? null) })),
  };
}

export const journeyGrid = (cells: readonly JourneyStep[]) => gridOf(cells, (c) => c.step, JOURNEY_STEPS);
export const languageGrid = (cells: readonly LanguageCell[]) => gridOf(cells, (c) => c.language, LANGUAGES);
export const channelGrid = (cells: readonly ChannelCell[]) => gridOf(cells, (c) => c.channel, CHANNELS);

/** The continuation as a percentage; null (a cell is held back, or the first step) is null, never "0 %". */
export function formatContinuation(rate: number | null, locale: AppLocale): string | null {
  return rate === null ? null : formatPercent(rate, locale);
}

/** The phase 2 route takes `day_from` / `day_to`; the page keeps `start` / `end`, kept only as ISO days. */
export function phaseTwoQuery(raw: Record<string, string | string[] | undefined>): URLSearchParams {
  const query = new URLSearchParams();
  for (const [from, to] of [["start", "day_from"], ["end", "day_to"]] as const) {
    const value = Array.isArray(raw[from]) ? raw[from][0] : raw[from];
    if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(`${value}T00:00:00Z`)))
      query.set(to, value);
  }
  return query;
}
