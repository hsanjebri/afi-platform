/**
 * Shapes the API's tenders and alerts for the Rassed dashboard. Pure counting and ordering only:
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
  due: string;
  days_left: number;
  level: AlertLevel;
  kind: (typeof RULE_KINDS)[number];
  rule_status: "active" | "to_confirm" | "inactive";
}

export function statusCounts(lots: readonly TenderLot[]): Record<TenderStatus, number> {
  const counts = Object.fromEntries(STATUSES.map((s) => [s, 0])) as Record<TenderStatus, number>;
  for (const lot of lots) if (lot.status in counts) counts[lot.status] += 1;
  return counts;
}

export interface Summary {
  lots: number;
  inProgress: number;
  underEvaluation: number;
  alerts: number;
  urgent: number;
  j120Expired: number;
}

/** Lots still moving through the procedure: launched, not signed, not unsuccessful. */
export function summarize(lots: readonly TenderLot[], alerts: readonly Alert[]): Summary {
  const counts = statusCounts(lots);
  const finished = counts.not_launched + counts.signed + counts.unsuccessful;
  return {
    lots: lots.length,
    inProgress: lots.length - finished,
    underEvaluation: counts.under_evaluation,
    alerts: alerts.length,
    urgent: alerts.filter((a) => a.level === "escalation" || a.level === "overdue").length,
    j120Expired: alerts.filter((a) => a.milestone === "j120" && a.days_left < 0).length,
  };
}

/** The pipeline steps with their counts and each step's share of the largest step (0 to 1). */
export function pipeline(lots: readonly TenderLot[]): Array<{ status: TenderStatus; count: number; share: number }> {
  const counts = statusCounts(lots);
  const max = Math.max(1, ...PIPELINE.map((s) => counts[s]));
  return PIPELINE.map((status) => ({ status, count: counts[status], share: counts[status] / max }));
}

/** The alerts to show first: most severe, then the most overdue or nearest. */
export function watchlist(alerts: readonly Alert[], limit = 8): Alert[] {
  const rank = (l: AlertLevel) => LEVELS.indexOf(l);
  return [...alerts].sort((a, b) => rank(a.level) - rank(b.level) || a.days_left - b.days_left).slice(0, limit);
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
