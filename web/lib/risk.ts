/**
 * Offer-expiry risk as the dashboard shows it (#74). The risk itself is computed by the platform
 * (proc_or, Monte Carlo): this file only sorts it into a colour and writes it the way proc_or does
 * ("> 99 %" / "< 1 %" for simulated extremes, a whole percent otherwise).
 */

/** One place for the colour thresholds: red from 50 % (proc_or's default "at risk" threshold), orange from 20 %. */
export const RISK_THRESHOLDS = { high: 0.5, watch: 0.2 } as const;

/** The steps proc_or reports as "current step" (proc_contracts STEPS). */
export const RISK_STEPS = [
  "tuneps_insertion",
  "opening",
  "sent_for_evaluation",
  "evaluation_report",
  "commission_submission",
  "board_date",
  "signature_date",
] as const;

export interface LotRisk {
  lot_id: string;
  n: number;
  status: string;
  j120: string | null;
  days_left: number | null;
  risk: number | null;
  simulated: boolean;
  label: string; // "simulé" or "constaté", from the API
  current_step: string | null;
  signature_p10?: string | null;
  signature_p50?: string | null;
  signature_p90?: string | null;
  risk_display?: string;
  flags?: string[];
}

export interface OpenRisks {
  as_of: string;
  label: string;
  lots: LotRisk[];
}

export type RiskTone = "high" | "watch" | "low" | "none";

export function riskTone(risk: number | null | undefined): RiskTone {
  if (risk === null || risk === undefined || Number.isNaN(risk)) return "none";
  if (risk >= RISK_THRESHOLDS.high) return "high";
  if (risk >= RISK_THRESHOLDS.watch) return "watch";
  return "low";
}

/**
 * The percentage only, written like proc_or's format_risk: 10 000 draws cannot prove 0 % or 100 %, so
 * simulated extremes read "> 99 %" / "< 1 %"; facts (offers already expired) read as they are.
 */
export function riskPercent(risk: number | null | undefined, simulated: boolean): string {
  if (risk === null || risk === undefined || Number.isNaN(risk)) return "—";
  if (simulated && risk > 0.99) return "> 99 %";
  if (simulated && risk < 0.01) return "< 1 %";
  return `${Math.floor(risk * 100 + 0.5)} %`; // half-up, as proc_or
}

/** The risks by lot id, for the dashboard rows (one alert row per lot and milestone). */
export function risksByLot(risks: readonly LotRisk[]): Map<string, LotRisk> {
  return new Map(risks.map((r) => [r.lot_id, r]));
}

/** The step holding the lot up, or null when there is none to name (expired, or an unknown step). */
export function blockingStep(r: LotRisk): (typeof RISK_STEPS)[number] | null {
  return (RISK_STEPS as readonly string[]).includes(r.current_step ?? "")
    ? (r.current_step as (typeof RISK_STEPS)[number])
    : null;
}

/** At risk: worth opening "what would save this tender" (#86). Same threshold as the red chip. */
export function atRisk(r: LotRisk | undefined): boolean {
  return r !== undefined && riskTone(r.risk) === "high";
}
