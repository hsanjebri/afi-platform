/**
 * The session planner (#75): the commission / board plan as AFI runs it today (first come, first served) beside
 * the plan proposed by the optimiser (proc_or, CP-SAT). Every plan, date and risk comes from the API; this file
 * only lines the two plans up, places dates on a time axis and builds the what-if request from the sliders.
 */

export interface Assignment {
  lot_id: string;
  n: number;
  j120: string | null;
  needs_commission: boolean;
  release_date: string | null;
  commission_session: string | null;
  board_session: string | null;
  projected_signature: string | null;
  expired: boolean;
  waiting_days: number | null;
  flags: string[];
}

export interface SessionLoad {
  kind: "commission" | "board";
  date: string;
  capacity: number;
  used: number;
}

export interface CurrentPractice {
  rule: string;
  assignments: Assignment[];
  expired_count: number;
  session_load: SessionLoad[];
  saved_by_optimisation: string[];
  lost_by_optimisation: string[];
  label: string;
}

export interface RunInfo {
  as_of: string;
  n_runs: number;
  assumptions: string[];
  settings: { commission_capacity: number; board_capacity: number; horizon_days: number };
}

export interface ScheduleResult {
  solver_status: string;
  assignments: Assignment[];
  expired_count: number;
  already_expired: string[];
  session_load: SessionLoad[];
  label: string;
  run: RunInfo;
  current_practice: CurrentPractice | null;
}

export interface LotDelta {
  lot_id: string;
  n: number;
  old_risk: number | null;
  new_risk: number | null;
  saved: boolean;
  old_simulated: boolean;
  new_simulated: boolean;
}

export interface WhatIfResult {
  as_of: string;
  risk_threshold: number;
  lots: LotDelta[];
  expected_expirations_old: number;
  expected_expirations_new: number;
  saved_by_risk: string[];
  saved_by_schedule: string[];
  old_schedule: { expired_count: number };
  new_schedule: { expired_count: number };
}

// ---- dates (ISO days, counted in UTC so no time zone moves a session) ----------------------
const DAY = 86_400_000;

export function dayNumber(iso: string): number {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return Math.round(Date.UTC(y, m - 1, d) / DAY);
}

export function isoDay(day: number): string {
  return new Date(day * DAY).toISOString().slice(0, 10);
}

export function addDays(iso: string, days: number): string {
  return isoDay(dayNumber(iso) + days);
}

// ---- the two plans, lot by lot -------------------------------------------------------------
export type RowOutcome = "saved" | "lost" | "same";

export interface PlanRow {
  lot_id: string;
  n: number;
  j120: string | null;
  current: Assignment | null;
  optimised: Assignment;
  outcome: RowOutcome;
  moved: boolean; // the optimiser picks another commission or board session
}

/** One row per lot of the optimised plan, with the current practice beside it. Saved and lost lots first. */
export function planRows(schedule: ScheduleResult): PlanRow[] {
  const current = new Map((schedule.current_practice?.assignments ?? []).map((a) => [a.lot_id, a]));
  const saved = new Set(schedule.current_practice?.saved_by_optimisation ?? []);
  const lost = new Set(schedule.current_practice?.lost_by_optimisation ?? []);
  const rank: Record<RowOutcome, number> = { saved: 0, lost: 1, same: 2 };
  const rows = schedule.assignments.map((a): PlanRow => {
    const c = current.get(a.lot_id) ?? null;
    return {
      lot_id: a.lot_id,
      n: a.n,
      j120: a.j120,
      current: c,
      optimised: a,
      outcome: saved.has(a.lot_id) ? "saved" : lost.has(a.lot_id) ? "lost" : "same",
      moved: c !== null && (c.commission_session !== a.commission_session || c.board_session !== a.board_session),
    };
  });
  const j120 = (r: PlanRow) => (r.j120 ? dayNumber(r.j120) : Number.MAX_SAFE_INTEGER);
  return rows.sort((a, b) => rank[a.outcome] - rank[b.outcome] || j120(a) - j120(b) || a.lot_id.localeCompare(b.lot_id));
}

export interface PlanSummary {
  lots: number;
  expiredNow: number;
  expiredOptimised: number;
  saved: number;
  lost: number;
  moved: number;
}

export function summarizePlans(schedule: ScheduleResult, rows: readonly PlanRow[]): PlanSummary {
  return {
    lots: rows.length,
    expiredNow: schedule.current_practice?.expired_count ?? schedule.expired_count,
    expiredOptimised: schedule.expired_count,
    saved: rows.filter((r) => r.outcome === "saved").length,
    lost: rows.filter((r) => r.outcome === "lost").length,
    moved: rows.filter((r) => r.moved).length,
  };
}

// ---- time axis --------------------------------------------------------------------------------
export interface Axis {
  start: number; // day numbers
  end: number;
}

/** From the reference day to a week after the last date shown, at least eight weeks wide. */
export function axisFor(asOf: string, rows: readonly PlanRow[]): Axis {
  const start = dayNumber(asOf);
  let last = start;
  for (const r of rows) {
    for (const a of [r.current, r.optimised]) {
      for (const d of [a?.commission_session, a?.board_session, a?.projected_signature, r.j120]) {
        if (d) last = Math.max(last, dayNumber(d));
      }
    }
  }
  return { start, end: Math.max(last + 7, start + 56) };
}

/** Where a date sits on the axis, from 0 (start) to 1 (end), clamped. */
export function position(iso: string, axis: Axis): number {
  const p = (dayNumber(iso) - axis.start) / (axis.end - axis.start);
  return Math.min(1, Math.max(0, p));
}

/** The first day of each month inside the axis, except one too close to the start to leave room for "today". */
export function monthTicks(axis: Axis, minGap = 0.06): string[] {
  const out: string[] = [];
  const d = new Date(axis.start * DAY);
  let cursor = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1) / DAY;
  while (cursor <= axis.end) {
    if ((cursor - axis.start) / (axis.end - axis.start) >= minGap) out.push(isoDay(cursor));
    const c = new Date(cursor * DAY);
    cursor = Date.UTC(c.getUTCFullYear(), c.getUTCMonth() + 1, 1) / DAY;
  }
  return out;
}

// ---- what-if from the sliders ----------------------------------------------------------------
export const EXTRA_PER_WEEK = { min: 0, max: 2 } as const;
export const FASTER_EVALUATION = { min: 0, max: 50, step: 10 } as const; // percent

/** Mid-week days for the extra commission sessions: the default calendar meets on the reference weekday. */
const EXTRA_OFFSETS: Record<number, number[]> = { 0: [], 1: [3], 2: [2, 4] };

/** Extra sessions: `perWeek` more each week over the horizon, at the calendar's capacity. */
export function extraSessions(asOf: string, perWeek: number, horizonDays: number, capacity: number) {
  const offsets = EXTRA_OFFSETS[Math.min(EXTRA_PER_WEEK.max, Math.max(EXTRA_PER_WEEK.min, Math.trunc(perWeek)))];
  const out: Array<{ date: string; capacity: number }> = [];
  for (let week = 0; week * 7 <= horizonDays; week++) {
    for (const off of offsets) {
      const day = week * 7 + off;
      if (day <= horizonDays) out.push({ date: addDays(asOf, day), capacity });
    }
  }
  return out;
}

export const SESSION_KINDS = ["commission", "board"] as const;
export type SessionKind = (typeof SESSION_KINDS)[number];

export interface Scenario {
  extraPerWeek: number;
  extraKind: SessionKind;
  fasterPct: number;
}

export function clampScenario(raw: { extraPerWeek: unknown; extraKind?: unknown; fasterPct: unknown }): Scenario {
  const num = (v: unknown) => (typeof v === "number" ? v : Number(v));
  const extra = Math.trunc(num(raw.extraPerWeek));
  const faster = Math.round(num(raw.fasterPct) / FASTER_EVALUATION.step) * FASTER_EVALUATION.step;
  return {
    extraPerWeek: Number.isFinite(extra) ? Math.min(EXTRA_PER_WEEK.max, Math.max(EXTRA_PER_WEEK.min, extra)) : 0,
    extraKind: raw.extraKind === "board" ? "board" : "commission",
    fasterPct: Number.isFinite(faster) ? Math.min(FASTER_EVALUATION.max, Math.max(FASTER_EVALUATION.min, faster)) : 0,
  };
}

/** The POST /or/what-if body: base settings as today, the scenario as changes. */
export function whatIfRequest(
  s: Scenario,
  asOf: string,
  horizonDays: number,
  capacity: { commission: number; board: number },
) {
  const changes: Record<string, unknown> = {};
  if (s.extraPerWeek > 0) {
    changes[`extra_${s.extraKind}_sessions`] = extraSessions(asOf, s.extraPerWeek, horizonDays, capacity[s.extraKind]);
  }
  if (s.fasterPct > 0) changes.evaluation_factor = Math.round((1 - s.fasterPct / 100) * 100) / 100;
  return { changes };
}

export function isNeutral(s: Scenario): boolean {
  return s.extraPerWeek === 0 && s.fasterPct === 0;
}

/** Lots the scenario saves, by risk or by schedule, once each. */
export function savedLots(r: WhatIfResult): string[] {
  return [...new Set([...r.saved_by_schedule, ...r.saved_by_risk])].sort((a, b) => a.localeCompare(b, "fr", { numeric: true }));
}

/** Lots whose risk moves by a whole point or more, biggest drop first. */
export function movedRisks(r: WhatIfResult): LotDelta[] {
  return r.lots
    .filter((d) => d.old_risk !== null && d.new_risk !== null && Math.abs(d.new_risk - d.old_risk) >= 0.01)
    .sort((a, b) => a.new_risk! - a.old_risk! - (b.new_risk! - b.old_risk!));
}

/** A risk as proc_or writes it: "> 99 %" / "< 1 %" for simulated extremes, a whole percent otherwise. */
export function percent(risk: number | null, simulated: boolean): string {
  if (risk === null || Number.isNaN(risk)) return "—";
  if (simulated && risk > 0.99) return "> 99 %";
  if (simulated && risk < 0.01) return "< 1 %";
  return `${Math.floor(risk * 100 + 0.5)} %`;
}
