/**
 * Internal rules (#62): the shapes the API answers and the requests it takes (platform/modules/proc_rules/adapters/http.py),
 * and what a refusal means on screen. An internal rule counts only after a named person validated the snapshot they
 * reviewed; the screen shows the state the API computed and never decides one.
 */
import type { Role } from "./roles";

export type InternalAction = "validate" | "deactivate" | "undo";
export type RuleStatus = "active" | "inactive" | "review_needed" | string;

/** One internal rule as the API's CitationState gives it (only the fields the screen reads). */
export interface InternalRuleState {
  rule_id: string;
  kind: string;
  status: RuleStatus;
  review_needed: boolean;
  fingerprint: string;
  note: string | null;
  flags: string[];
}

export interface RuleDecisionRow {
  decision_id: number;
  rule_id: string;
  action: InternalAction;
  decided_by: string;
  role: string;
  reason: string;
  effective_at: string;
}

/** Roles that may decide, equal to INTERNAL_ROLES in proc_rules (the API checks them too; a test pins this copy). */
export const INTERNAL_DECIDERS: readonly Role[] = ["legal_admin", "director_general"];

export const MAX_REASON_LENGTH = 500;

export function canDecide(roles: readonly Role[]): boolean {
  return roles.some((role) => INTERNAL_DECIDERS.includes(role));
}

/** The request body of a decision; the person and the role come from the session on the server, never from here. */
export function decisionRequest(
  action: InternalAction,
  reason: string,
  fingerprint?: string,
): { path: string; body: Record<string, string> } | null {
  const cleaned = reason.trim();
  if (cleaned.length === 0 || cleaned.length > MAX_REASON_LENGTH) return null;
  if (action === "validate") {
    if (!/^[0-9a-f]{64}$/.test(fingerprint ?? "")) return null;
    return { path: "validate", body: { fingerprint: fingerprint!, reason: cleaned } };
  }
  return { path: action, body: { reason: cleaned } };
}

export type DecisionError = "invalid" | "forbidden" | "unknownRule" | "conflict" | "unavailable";

/** A refusal's HTTP status as the message to show (status 0: the API could not be reached). */
export function decisionError(status: number): DecisionError {
  if (status === 403 || status === 401) return "forbidden";
  if (status === 404) return "unknownRule";
  if (status === 409) return "conflict"; // changed since reviewed, note not received, or nothing to undo
  if (status === 400 || status === 422) return "invalid";
  return "unavailable";
}

/** The label key of a rule's state: a rule that needs a new review is shown as such, never as active. */
export function statusKey(rule: Pick<InternalRuleState, "status" | "review_needed">): "active" | "reviewNeeded" | "inactive" {
  if (rule.review_needed) return "reviewNeeded";
  return rule.status === "active" ? "active" : "inactive";
}
