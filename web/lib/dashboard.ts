/**
 * Shared constants and small helpers for tenders and alerts. Pure formatting only:
 * every date, delay and alert level comes from the API (proc_contracts), never from here.
 */

export const STATUSES = [
  "not_launched",
  "published",
  "opened",
  "under_evaluation",
  "evaluated",
  "at_commission",
  "approved_waiting_signature",
  "signed",
  "unsuccessful",
] as const;
export type TenderStatus = (typeof STATUSES)[number];

/** The procurement steps a launched tender moves through, in order. */
export const PIPELINE: readonly TenderStatus[] = [
  "published",
  "opened",
  "under_evaluation",
  "evaluated",
  "at_commission",
  "approved_waiting_signature",
  "signed",
];

export const LEVELS = ["escalation", "overdue", "due", "reminder"] as const;
export type AlertLevel = (typeof LEVELS)[number];

export const MILESTONES = ["j60", "j120_minus_45", "j90", "j120", "control_commission_opinion"] as const;
export const RULE_KINDS = ["legal", "contractual", "internal", "recommendation"] as const;

export interface TenderLot {
  id: string;
  n: number;
  status: TenderStatus;
  object?: string | null;
}

export interface Alert {
  lot_id: string;
  n: number;
  lot_label: string;
  milestone: string;
  trigger_entry?: number | null;
  due: string;
  days_left: number;
  level: AlertLevel;
  kind: (typeof RULE_KINDS)[number];
  rule_status: "active" | "to_confirm" | "inactive";
}

/**
 * How full the deadline gauge is: 1 when the deadline has passed, otherwise the share of a
 * 120-day window already used. Clamped to [0, 1].
 */
export function deadlineGauge(daysLeft: number, window = 120): number {
  if (daysLeft <= 0) return 1;
  return Math.min(1, Math.max(0, 1 - daysLeft / window));
}

/** The lot number inside a lot id ("11.2" -> 2), or null for a single-lot tender ("11"). */
export function lotNumber(lotId: string): number | null {
  const [, lot] = lotId.split(".");
  return lot && /^\d+$/.test(lot) ? Number(lot) : null;
}
