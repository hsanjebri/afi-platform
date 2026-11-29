/**
 * The morning briefing (#88) on screen: the same code-built text the Telegram job sends to the Director General,
 * read here and heard on demand. Nothing is written by a model; the audio is fetched when asked and never kept.
 */
import type { Role } from "./roles";

export const MORNING_ROLES: readonly Role[] = ["director_general"];

export function canReadMorning(roles: readonly Role[]): boolean {
  return roles.some((r) => MORNING_ROLES.includes(r));
}

export interface MorningView {
  as_of: string;
  text: string;
  est_seconds: number;
  truncated: boolean;
  facts: { critical_total: number; new_alerts: unknown[]; turned_critical: unknown[]; uncomputed_total: number };
}

export function isMorningView(x: unknown): x is MorningView {
  if (typeof x !== "object" || x === null) return false;
  const v = x as Record<string, unknown>;
  const f = v.facts as Record<string, unknown> | undefined;
  return (
    typeof v.as_of === "string" &&
    typeof v.text === "string" &&
    typeof v.est_seconds === "number" &&
    typeof f === "object" && f !== null &&
    typeof f.critical_total === "number" &&
    Array.isArray(f.new_alerts) &&
    Array.isArray(f.turned_critical)
  );
}

/** The text in paragraphs, one per sentence ending, for reading on screen. */
export function sentences(text: string): string[] {
  return text
    .split(/(?<=[.!?])\s+/)
    .map((s) => s.trim())
    .filter(Boolean);
}
