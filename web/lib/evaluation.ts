/**
 * The evaluation table of one lot (GET /lots/{lot_id}/evaluation, platform/modules/proc_evaluation/models.py).
 * Amounts and percentages arrive as strings (Decimal); nothing here sorts, ranks or recommends an offer.
 */
import type { Role } from "./roles";

export type FlagKind = "legal" | "contractual" | "internal" | "recommendation";
export type FlagStatus = "active" | "to_confirm" | "inactive";
export type EntryLabel = "recorded" | "simulé";

export interface EvaluationFlag {
  code: string;
  kind: FlagKind;
  rule_id: string | null;
  status: FlagStatus | null;
  article: string | null;
  version: string | null;
  flags: string[];
}

export interface OfferRow {
  position: number;
  entry_id: number | null;
  bidder: string;
  received_on: string;
  amount_excl_vat: string;
  deviation_from_others_pct: string | null;
  label: EntryLabel;
  flags: EvaluationFlag[];
}

export interface SessionRow {
  entry_id: number | null;
  body: string;
  number: string | null;
  held_on: string;
  opinion: string | null;
  label: EntryLabel;
}

export interface OfferStatistics {
  count: number;
  minimum: string;
  maximum: string;
  median: string;
  spread_pct: string;
}

export interface EvaluationTable {
  lot_id: string;
  n: number;
  lot_label: string | null;
  as_of: string;
  opening: string | null;
  j120: string | null;
  days_to_j120: number | null;
  evaluation_days: number | null;
  offers: OfferRow[];
  sessions: SessionRow[];
  statistics: OfferStatistics | null;
  flags: EvaluationFlag[];
  simulated: boolean;
  label: EntryLabel;
  level: "confidential";
}

/** Who reads the table (platform/app/access.py, EVALUATION_READERS): the committee side only. */
export const EVALUATION_READERS: readonly Role[] = [
  "procurement_officer",
  "committee_secretariat",
  "director_general",
  "evaluation_member",
];

export function canReadEvaluation(roles: readonly string[]): boolean {
  return roles.some((r) => (EVALUATION_READERS as readonly string[]).includes(r));
}

/** Every flag code the platform can raise (proc_evaluation). */
export const FLAG_CODES = [
  "abnormally_low_screen",
  "far_above_screen",
  "identical_amount",
  "duplicate_bidder",
  "bid_after_opening",
  "no_offers",
  "single_offer",
  "screening_not_run",
  "evaluation_over_target",
  "simulated_entries",
] as const;

export function flagMessageKey(code: string): string {
  return `evaluation.flag.${code}`;
}

/** What a flag rests on: a threshold still to confirm, an inactive internal rule, or a cited article. */
export function ruleBasisKey(flag: Pick<EvaluationFlag, "status" | "article" | "version">): string | null {
  if (flag.status === null) return null;
  if (flag.status === "inactive") return "evaluation.basis.inactive";
  if (flag.status === "active" && flag.article && flag.version) return "evaluation.basis.cited";
  return "evaluation.basis.to_confirm";
}

export function evaluationPath(n: number | string): string {
  return `/rassed/ao/${n}/evaluation`;
}
