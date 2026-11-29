/**
 * Shapes the integrity alerts (proc_contracts, rules of proc_rules) for the integrity page. Labels,
 * message keys and formatting only: every figure, threshold and comparison comes from the API as a
 * decimal string and is shown as received, never recomputed here.
 */
import type { AppLocale } from "@/i18n/routing";
import { registerHref, type StoredAlert, type View } from "./alerts";
import type { AlertLevel } from "./dashboard";

export const SIGNAL_MILESTONES = [
  "integrity_split_min",
  "integrity_split_max",
  "integrity_single_offer",
  "integrity_low_offer",
] as const;

export const THRESHOLD_NAMES = ["article_50_min", "article_50_max", "max_offers", "min_ratio_to_estimate"] as const;

export const INTEGRITY_RULE_IDS = [
  "integrity_split_purchase",
  "integrity_single_offer",
  "integrity_abnormally_low_offer",
] as const;

/** As `NotEvaluated.reason` in platform/modules/proc_rules/integrity.py. */
export const NOT_EVALUATED_REASONS = [
  "rule_inactive",
  "category_unknown",
  "no_estimate",
  "offer_count_unknown",
  "procedure_unknown",
  "not_competitive",
  "no_offer_amount",
  "no_confirmed_estimate",
  "estimate_shared",
  "estimate_not_per_lot",
  "lot_unsuccessful",
  "no_planned_month",
  "rule_invalid",
] as const;

/** Every flag an integrity alert can carry. */
export const INTEGRITY_FLAGS = [
  "to_confirm",
  "at_boundary_inclusivity_to_confirm",
  "category_from_title",
  "estimate_basis_to_confirm",
  "amount_basis_to_confirm",
  "offer_count_to_confirm",
] as const;

export const REGISTERS = ["alerts", "integrity"] as const;
export type Register = (typeof REGISTERS)[number];

/** As `IntegrityMember` in platform/modules/proc_rules/integrity.py. */
export interface IntegrityMember {
  ref: string;
  ref_kind: "plan_line" | "lot";
  n: number;
  amount: string | null;
}

/** As `IntegrityEvidence` in platform/modules/proc_rules/integrity.py. Amounts are decimal strings. */
export interface IntegrityEvidence {
  signal: "split_purchase" | "single_offer" | "abnormally_low_offer";
  threshold_name: (typeof THRESHOLD_NAMES)[number];
  threshold_value: string;
  compared_value: string;
  category: string | null;
  members: IntegrityMember[];
  estimate: string | null;
  offer_source: string | null;
  threshold_rule_id: string | null;
  article: string | null;
  version: string | null;
  formula: string;
}

/** As `IntegrityCoverage` in platform/modules/proc_contracts/contract.py: counts only. */
export interface IntegrityCoverage {
  rule_id: string;
  kind: "legal" | "contractual" | "internal" | "recommendation";
  status: "active" | "to_confirm" | "inactive";
  evaluated: number;
  signals: number;
  not_evaluated: Record<string, number>;
}

/** As `IntegrityView` in platform/modules/proc_contracts/contract.py. */
export interface IntegrityView {
  alerts: StoredAlert[];
  coverage: IntegrityCoverage[];
  as_of: string;
}

const has = (list: readonly string[], value: string) => list.includes(value);

/** Message key (inside the `integrity` namespace) of a signal, from the alert's milestone. */
export function signalName(milestone: string): string {
  return has(SIGNAL_MILESTONES, milestone) ? `signal.${milestone}` : "signal.unknown";
}

/** Message key (inside the `integrity` namespace) of a threshold name. */
export function thresholdLabel(name: string): string {
  return has(THRESHOLD_NAMES, name) ? `threshold.${name}` : "threshold.unknown";
}

/** Message key (inside the `integrity` namespace) of a reason a subject was not evaluated. */
export function reasonLabel(reason: string): string {
  return has(NOT_EVALUATED_REASONS, reason) ? `reason.${reason}` : "reason.unknown";
}

/** Message key (inside the `integrity` namespace) of a flag. */
export function flagLabel(flag: string): string {
  return has(INTEGRITY_FLAGS, flag) ? `flag.${flag}` : "flag.unknown";
}

/** Message key (inside the `integrity` namespace) of an integrity rule. */
export function ruleName(ruleId: string): string {
  return has(INTEGRITY_RULE_IDS, ruleId) ? `rule.${ruleId}` : "rule.unknown";
}

/** An absent `family` reads as a deadline: only an explicit "integrity" is an integrity alert. */
export function isIntegrity(alert: Pick<StoredAlert, "family">): boolean {
  return alert.family === "integrity";
}

/**
 * A decimal string with its digits grouped, kept digit for digit: it never goes through `Number`,
 * so no digit is rounded away. A string that is not a plain decimal is returned as received.
 */
export function formatAmount(value: string, locale: AppLocale): string {
  const m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(value);
  if (!m) return value;
  const [, sign, int, frac] = m;
  const group = locale === "ar" ? "," : " ";
  const point = locale === "ar" ? "." : ",";
  const grouped = int.replace(/\B(?=(\d{3})+(?!\d))/g, group);
  return `${sign}${grouped}${frac === undefined ? "" : point + frac}`;
}

/**
 * Where acknowledging returns to: the integrity page for "integrity", the register for anything
 * else (an unknown or hostile value never becomes a redirect target).
 */
export function ackReturnHref(register: unknown, view: View, level: AlertLevel | null): string {
  if (register === "integrity") return "/rassed/alerts/integrite";
  return registerHref(view, level);
}
