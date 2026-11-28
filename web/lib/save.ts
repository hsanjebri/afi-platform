/**
 * "What would save this tender" (#86): reads GET /tenders/{n}/save. The search (which lever, which date, the new
 * risk) runs in proc_or; this file only orders the results and names each lever and alternative in the
 * person's language. A proposal: deciding and organising a session stays with the Director General (BF18).
 */

export const SAVE_STATUSES = ["saved", "cannot_save", "expired", "already_safe", "not_open"] as const;
export type SaveStatus = (typeof SAVE_STATUSES)[number];
export const LEVERS = ["sign_within", "report_by", "commission_session", "board_session"] as const;
export type Lever = (typeof LEVERS)[number];

export interface SaveAction {
  lever: Lever;
  on: string | null;
  days: number | null;
  description: string; // French, from proc_or
}

export interface SaveOption {
  actions: SaveAction[];
  effort: number;
  risk: number;
  signature_p50: string | null;
}

export interface SaveResult {
  lot_id: string;
  n: number;
  status: SaveStatus;
  threshold: number;
  current_risk: number | null;
  current_simulated: boolean;
  options: SaveOption[];
  alternatives: string[];
  alternatives_kind: "recommendation";
  alternatives_status: "to_confirm";
  evaluated_scenarios: number;
  label: string;
  assumptions: string[];
}

/** Lots needing a decision first: no lever, then expired, then saved; already safe and closed lots last. */
const STATUS_RANK: Record<SaveStatus, number> = { cannot_save: 0, expired: 1, saved: 2, already_safe: 3, not_open: 4 };

export function orderResults(results: readonly SaveResult[]): SaveResult[] {
  return [...results].sort(
    (a, b) => STATUS_RANK[a.status] - STATUS_RANK[b.status] || a.lot_id.localeCompare(b.lot_id, "fr", { numeric: true }),
  );
}

/** Options as proc_or ranks them (least effort first); the first one is the smallest change. */
export function hasAlternatives(r: SaveResult): boolean {
  return (r.status === "cannot_save" || r.status === "expired") && r.alternatives.length > 0;
}

/**
 * The two alternatives proc_or proposes when no lever saves a lot, as message keys, so the Arabic page can show
 * them translated. An unknown text (proc_or changed its wording) is shown as sent, in French.
 */
export const KNOWN_ALTERNATIVES: Record<string, string> = {
  "Vérifier avec le juriste la possibilité de demander aux soumissionnaires la prolongation de la validité de leurs offres (à confirmer).":
    "extendValidity",
  "Préparer la relance de la consultation si la prolongation n'est pas possible.": "relaunch",
};

export function alternativeKey(text: string): string | null {
  return KNOWN_ALTERNATIVES[text] ?? null;
}

/** A tender number from the route, or null when it is not one. */
export function parseTender(raw: string | undefined): number | null {
  if (!raw || !/^\d{1,6}$/.test(raw)) return null;
  return Number(raw);
}

/** proc_or's default "at risk" threshold: from here a lot is worth opening this screen, and its chip is red. */
export const SAVE_THRESHOLD = 0.5;

export type RiskTone = "high" | "watch" | "low" | "none";

/** The chip colour: red from SAVE_THRESHOLD, orange from 20 %. */
export function riskTone(risk: number | null | undefined): RiskTone {
  if (risk === null || risk === undefined || Number.isNaN(risk)) return "none";
  if (risk >= SAVE_THRESHOLD) return "high";
  if (risk >= 0.2) return "watch";
  return "low";
}

/**
 * The percentage written like proc_or's format_risk: 10 000 draws cannot prove 0 % or 100 %, so simulated
 * extremes read "> 99 %" / "< 1 %"; facts (offers already expired) read as they are.
 */
export function riskPercent(risk: number | null | undefined, simulated: boolean): string {
  if (risk === null || risk === undefined || Number.isNaN(risk)) return "—";
  if (simulated && risk > 0.99) return "> 99 %";
  if (simulated && risk < 0.01) return "< 1 %";
  return `${Math.floor(risk * 100 + 0.5)} %`; // half-up, as proc_or
}

/**
 * A watchlist row gets the "what would save it" link when the risk the watchlist shows is at or above the
 * threshold, or its offers have expired (the screen then lists the alternatives). Restricted or failed risks: none.
 */
export function offersSaveLink(row: { risk_status: string; risk: number | null }): boolean {
  if (row.risk_status === "expired") return true;
  return row.risk_status === "computed" && row.risk !== null && row.risk >= SAVE_THRESHOLD;
}
