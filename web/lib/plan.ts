/**
 * Annual plan versus tracking table (#52) on screen: which plan line each tracked tender carries out, proposed by
 * code or confirmed by a person, and planned month versus actual month per step. A person confirms each link.
 */

export type MatchStatus = "confirmed" | "proposed" | "unmatched";
export type MatchReason =
  | "no_plan_line_of_this_kind"
  | "no_plan_line_in_this_zone"
  | "titles_too_different"
  | "plan_line_taken"
  | "no_plan_line_confirmed";

export interface StepGap {
  step: string;
  tracked_step: string | null;
  planned: string | null;
  actual: string | null;
  months_late: number | null;
}

export interface PlanMatch {
  n: number;
  plan_n: number | null;
  status: MatchStatus;
  decided_by_person: boolean;
  score: number | null;
  reason: MatchReason | null;
  kind: string;
  zone: string | null;
  steps: StepGap[];
}

export interface PlanMatchReport {
  tenders: PlanMatch[];
  unmatched_plan_lines: { plan_n: number; object: string; kind: string; zone: string | null }[];
  consultations_excluded: number;
  to_decide: number;
}

export type PlanFilter = "to_decide" | "confirmed" | "all";
export const PLAN_FILTERS: readonly PlanFilter[] = ["to_decide", "confirmed", "all"];

/** platform/app/access.py: PUT /tenders/{n}/plan-link. */
export const PLAN_DECIDERS = ["procurement_officer"] as const;

export function canDecidePlan(roles: readonly string[]): boolean {
  return roles.some((r) => (PLAN_DECIDERS as readonly string[]).includes(r));
}

export function isPlanReport(x: unknown): x is PlanMatchReport {
  if (typeof x !== "object" || x === null) return false;
  const v = x as Record<string, unknown>;
  return Array.isArray(v.tenders) && Array.isArray(v.unmatched_plan_lines) && typeof v.to_decide === "number";
}

export function parsePlanFilter(raw: unknown): PlanFilter {
  const v = Array.isArray(raw) ? raw[0] : raw;
  return typeof v === "string" && (PLAN_FILTERS as readonly string[]).includes(v) ? (v as PlanFilter) : "to_decide";
}

/** Still waiting for a person: a proposal, or a tender with no line that nobody confirmed. */
export function toDecide(m: PlanMatch): boolean {
  return !m.decided_by_person;
}

export function filterMatches(matches: readonly PlanMatch[], filter: PlanFilter): PlanMatch[] {
  if (filter === "all") return [...matches];
  return matches.filter((m) => (filter === "to_decide" ? toDecide(m) : m.decided_by_person));
}

export interface PlanCounts {
  tracked: number;
  confirmed: number;
  proposed: number;
  unmatched: number;
  toDecide: number;
  lateSteps: number;
}

export function planCounts(report: PlanMatchReport): PlanCounts {
  const t = report.tenders;
  return {
    tracked: t.length,
    confirmed: t.filter((m) => m.decided_by_person).length,
    proposed: t.filter((m) => m.status === "proposed").length,
    unmatched: t.filter((m) => m.status === "unmatched").length,
    toDecide: report.to_decide,
    lateSteps: t.reduce((sum, m) => sum + m.steps.filter((s) => (s.months_late ?? 0) > 0).length, 0),
  };
}

/** The worst delay of a tender over its steps, in months, or null when no step can be compared. */
export function worstDelay(m: PlanMatch): number | null {
  const known = m.steps.map((s) => s.months_late).filter((v): v is number => v !== null);
  return known.length === 0 ? null : Math.max(...known);
}

/** "2026-04" as a short month in the screen's language. */
export function monthLabel(ym: string | null, locale: string): string {
  if (!ym || !/^\d{4}-\d{2}$/.test(ym)) return "—";
  return new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-FR", { month: "short", year: "numeric", timeZone: "UTC" }).format(
    new Date(`${ym}-01T00:00:00Z`),
  );
}

export const PLAN_NOTE_MAX = 2000;
export type PlanFormError = "invalid" | "forbidden" | "rejected" | "readOnly" | "unavailable";

/** The decision form: a tender number and a plan line number, or "none" for a tender with no plan line. */
export function parsePlanDecision(form: { get(name: string): unknown }):
  | { ok: true; value: { n: number; plan_n: number | null; note: string | null } }
  | { ok: false; error: PlanFormError } {
  const n = Number(form.get("n"));
  const rawPlan = String(form.get("plan_n") ?? "").trim();
  const note = String(form.get("note") ?? "").trim().slice(0, PLAN_NOTE_MAX);
  if (!Number.isInteger(n) || n <= 0) return { ok: false, error: "invalid" };
  let plan_n: number | null = null;
  if (rawPlan !== "none") {
    const p = Number(rawPlan);
    if (rawPlan === "" || !Number.isInteger(p) || p <= 0 || p > 9999) return { ok: false, error: "invalid" };
    plan_n = p;
  }
  return { ok: true, value: { n, plan_n, note: note === "" ? null : note } };
}

export function planError(status: number): PlanFormError {
  if (status === 401 || status === 403) return "forbidden";
  if (status === 422) return "rejected";
  if (status === 409) return "readOnly";
  return "unavailable";
}
