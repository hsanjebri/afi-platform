/**
 * Execution analysis screen (#159): types of the API answer, query parsing and the geometry of the délai ruler.
 * Every figure comes from proc_execution (code); this file only places them on screen.
 */

export const EXECUTION_STATUSES = ["on_track", "watch", "significant_delay", "critical"] as const;
export type ExecutionStatus = (typeof EXECUTION_STATUSES)[number];

export const RECOMMENDATION_CODES = [
  "follow_up",
  "site_meeting",
  "check_suspensions",
  "recovery_schedule",
  "formal_notice",
  "check_payments",
  "record_delivery",
  "penalty_letter",
  "close_out",
] as const;
export type RecommendationCode = (typeof RECOMMENDATION_CODES)[number];

export type PaymentSignal = "over_payment" | "under_payment" | "aligned";

/** Decimals arrive as strings from the API (Pydantic Decimal). */
export interface ExecutionAnalysis {
  contract_ref: string | null;
  as_of: string | null;
  physical_progress: string;
  financial_progress: string | null;
  time_consumed: string;
  time_source: "typed" | "dates";
  gap_points: string;
  progress_index: string | null;
  projected_total_pct: string | null;
  projected_overrun_pct: string | null;
  contractual_duration_days: number | null;
  contractual_end: string | null;
  projected_end: string | null;
  projected_delay_days: number | null;
  contractual_late: boolean;
  days_past_end: number | null;
  suspended_days: number;
  exposure: {
    days: number | null;
    penalty: string | null;
    cap: string | null;
    capped: boolean | null;
    formula: string | null;
    missing: string[];
    message: string;
  };
  financial_gap_points: string | null;
  payment_signal: PaymentSignal | null;
  status: ExecutionStatus;
  status_rule: string;
  threshold_kind: string;
  recommendations: { code: RecommendationCode; text: string; label: string }[];
  messages: string[];
  label: string | null;
}

/** One sample contract to pick, from the penalty lines. */
export interface SampleContract {
  ref: string;
  subject: string;
}

/** One line of GET /execution/penalties: a sample contract with its penalty as of a day (all figures from proc_execution). */
export interface PenaltyLine {
  contract: SampleContract & {
    tender_label: string;
    amount_excl_vat: string;
    due: string;
    physical_progress: string | null;
    /** Validated suspension days: they push the contractual end, as in the analysis. */
    suspension_days?: number;
    delivered?: string | null;
    delivered_source?: "sample" | "recorded" | null;
    payments?: { paid_on: string; amount_excl_vat: string }[];
  };
  state: "on_time" | "in_progress" | "late_ongoing" | "late_delivered";
  days_late: number;
  penalty: string;
  capped: boolean;
  /** #58: paid to the holder so far, what remains to pay, and the part of the penalty above what remains. */
  paid?: string;
  remaining_to_pay?: string;
  beyond_remaining?: string;
}

/** GET /execution/exposure: the sum of the current penalties, computed by proc_execution. */
export interface Exposure {
  total: string;
  paid?: string;
  remaining_to_pay?: string;
  beyond_remaining?: string;
  late_contracts: number;
  capped_contracts: number;
  contracts: number;
}

export type AnalysisQuery =
  | { mode: "ref"; ref: string }
  | { mode: "typed"; progress: number; time: number; financial: number | null }
  | { mode: "none" }
  | { mode: "invalid" };

const REF = /^S-\d{2}$/;

function one(raw: string | string[] | undefined): string | undefined {
  return Array.isArray(raw) ? raw[0] : raw;
}

/** "40", "40,5" or "40.5" -> 40.5; anything else (or outside 0–100) -> null. */
export function parsePercent(raw: string | undefined): number | null {
  if (raw === undefined) return null;
  const text = raw.trim().replace(",", ".");
  if (!/^\d{1,3}(\.\d{1,2})?$/.test(text)) return null;
  const value = Number(text);
  return value >= 0 && value <= 100 ? value : null;
}

/** The screen's query: a sample contract (?ref=S-05) or typed figures (?p=40&t=65[&f=30]). */
export function parseQuery(params: Record<string, string | string[] | undefined>): AnalysisQuery {
  const ref = one(params.ref);
  if (ref !== undefined) return REF.test(ref) ? { mode: "ref", ref } : { mode: "invalid" };
  const p = one(params.p);
  const t = one(params.t);
  const f = one(params.f);
  if (p === undefined && t === undefined) return { mode: "none" };
  const progress = parsePercent(p);
  const time = parsePercent(t);
  const financial = f === undefined || f.trim() === "" ? null : parsePercent(f);
  if (progress === null || time === null || (f !== undefined && f.trim() !== "" && financial === null)) {
    return { mode: "invalid" };
  }
  return { mode: "typed", progress, time, financial };
}

export type Tone = "safe" | "watch" | "critical";

export function statusTone(status: ExecutionStatus): Tone {
  return status === "on_track" ? "safe" : status === "critical" ? "critical" : "watch";
}

/**
 * The délai ruler: positions in % of the ruler's width. The ruler spans 0 → max(100 %, time, projection), so the
 * contractual end (100 %) stays visible and an overrun extends past it.
 */
export interface Ruler {
  span: number;          // the ruler's full length, in % of the contractual duration
  end: number;           // where the contractual end sits on the ruler (% of width)
  progress: number;      // width of the progress bar
  time: number;          // position of the time-consumed marker
  projected: number | null;
  gap: { from: number; to: number } | null; // hatched span between progress and time when progress is behind
}

export function ruler(a: Pick<ExecutionAnalysis, "physical_progress" | "time_consumed" | "projected_total_pct">): Ruler {
  const progress = Number(a.physical_progress);
  const time = Number(a.time_consumed);
  const projected = a.projected_total_pct === null ? null : Number(a.projected_total_pct);
  const span = Math.max(100, time, projected ?? 0);
  const at = (pct: number) => Math.round((pct / span) * 1000) / 10;
  return {
    span,
    end: at(100),
    progress: at(progress),
    time: at(time),
    projected: projected === null ? null : at(projected),
    gap: progress < time ? { from: at(progress), to: at(time) } : null,
  };
}

/** "25.0" -> "25", "0.62" -> "0,62" (fr) — the API rounds; this only drops a trailing ",0". */
export function decimal(value: string, locale: "fr" | "ar"): string {
  const n = Number(value);
  return new Intl.NumberFormat(locale === "ar" ? "ar-TN" : "fr-TN", { maximumFractionDigits: 2 }).format(n);
}

export function money(value: string, locale: "fr" | "ar"): string {
  return new Intl.NumberFormat(locale === "ar" ? "ar-TN" : "fr-TN", {
    minimumFractionDigits: 3,
    maximumFractionDigits: 3,
  }).format(Number(value));
}

/** The contractual end once validated suspensions are added: the date the analysis shows as « fin contractuelle ». */
export function extendedDue(due: string, suspensionDays: number | undefined): string {
  const days = suspensionDays ?? 0;
  if (days <= 0) return due;
  const d = new Date(`${due.slice(0, 10)}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}
