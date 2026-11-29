/**
 * Shapes the stored alerts (proc_contracts, #47) for the alert register. Filtering, counting and
 * labelling only: levels, due dates and statuses come from the API, never from here.
 */
import { LEVELS, RULE_KINDS, type AlertLevel } from "./dashboard";
import type { IntegrityEvidence } from "./integrity";
import type { Role } from "./roles";

export const ALERT_STATUSES = ["new", "acknowledged", "resolved"] as const;
export type AlertStatus = (typeof ALERT_STATUSES)[number];

export const ALERT_ACTIONS = ["raised", "level_changed", "seen_again", "acknowledged", "resolved", "evidence_changed"] as const;
export type AlertAction = (typeof ALERT_ACTIONS)[number];

/** The two views of the register: alerts still open (new or acknowledged) and closed ones. */
export const VIEWS = ["open", "resolved"] as const;
export type View = (typeof VIEWS)[number];

type RuleKind = (typeof RULE_KINDS)[number];
type RuleStatus = "active" | "to_confirm" | "inactive";

export interface LegalReference {
  rule_id: string;
  due: string;
  kind: RuleKind;
  rule_status: RuleStatus;
  source: string;
  article: string;
  version: string;
}

/** As `StoredAlert` in platform/modules/proc_contracts/contract.py. */
export interface StoredAlert {
  id: number;
  alert_key: string;
  lot_id: string;
  n: number;
  milestone: string;
  level: AlertLevel;
  due: string;
  days_left: number;
  rule_id: string;
  kind: RuleKind;
  rule_status: RuleStatus;
  source: string;
  message: string;
  audience: string[];
  flags: string[];
  legal_reference: LegalReference | null;
  /** Absent reads as a deadline. */
  family?: "deadline" | "integrity";
  evidence?: IntegrityEvidence | null;
  status: AlertStatus;
  first_raised_at: string;
  last_seen_at: string;
  resolved_at: string | null;
}

/** As `AlertHistoryEntry` in platform/modules/proc_contracts/contract.py. */
export interface AlertHistoryEntry {
  id: number;
  alert_id: number;
  at: string;
  action: AlertAction;
  by: string | null;
  note: string | null;
}

/**
 * The roles allowed to acknowledge, as `POST /alerts/{alert_id}/acknowledge` in
 * platform/app/access.py. The screen only hides the action; the API enforces it.
 */
export const ACKNOWLEDGE_ROLES: readonly Role[] = ["procurement_officer", "director_general"];

export function canAcknowledge(roles: readonly Role[]): boolean {
  return roles.some((r) => ACKNOWLEDGE_ROLES.includes(r));
}

/** The register view from the query string; anything unknown falls back to open alerts. */
export function parseView(value: unknown): View {
  return typeof value === "string" && (VIEWS as readonly string[]).includes(value) ? (value as View) : "open";
}

/** A level filter from the query string, or null for every level. */
export function parseLevel(value: unknown): AlertLevel | null {
  return typeof value === "string" && (LEVELS as readonly string[]).includes(value) ? (value as AlertLevel) : null;
}

/** A positive alert id from the query string, or null. */
export function parseId(value: unknown): number | null {
  if (typeof value !== "string" || !/^[1-9]\d{0,9}$/.test(value)) return null;
  return Number(value);
}

export function inView(alert: StoredAlert, view: View): boolean {
  return view === "resolved" ? alert.status === "resolved" : alert.status !== "resolved";
}

export interface Tally {
  open: number;
  resolved: number;
  toAcknowledge: number;
  urgent: number;
  byLevel: Record<AlertLevel, number>;
}

/** Counts for the register header and filters; `byLevel` and `urgent` count open alerts only. */
export function tally(alerts: readonly StoredAlert[]): Tally {
  const byLevel = Object.fromEntries(LEVELS.map((l) => [l, 0])) as Record<AlertLevel, number>;
  let open = 0;
  let toAcknowledge = 0;
  let urgent = 0;
  for (const a of alerts) {
    if (a.status === "resolved") continue;
    open += 1;
    if (a.status === "new") toAcknowledge += 1;
    if (a.level === "escalation" || a.level === "overdue") urgent += 1;
    if (a.level in byLevel) byLevel[a.level] += 1;
  }
  return { open, resolved: alerts.length - open, toAcknowledge, urgent, byLevel };
}

/**
 * The rows of one view, in register order: by level (most severe first), then the most overdue or
 * nearest. Acknowledging does not move a row, so the person sees the stamp where they acted.
 * Resolved alerts: most recently closed first.
 */
export function register(alerts: readonly StoredAlert[], view: View, level: AlertLevel | null): StoredAlert[] {
  const rows = alerts.filter((a) => inView(a, view) && (level === null || a.level === level));
  if (view === "resolved") {
    return rows.sort((a, b) => (b.resolved_at ?? "").localeCompare(a.resolved_at ?? "") || a.id - b.id);
  }
  const rank = (l: AlertLevel) => LEVELS.indexOf(l);
  return rows.sort((a, b) => rank(a.level) - rank(b.level) || a.days_left - b.days_left || a.id - b.id);
}

/** How a row is coloured: critical (red-orange), watch (orange) or info (blue). */
export function tone(level: AlertLevel): "critical" | "watch" | "info" {
  if (level === "escalation" || level === "overdue") return "critical";
  return level === "due" ? "watch" : "info";
}

/** Who made a history entry: the daily sync, the signed-in user, or another staff member. */
export function actor(entry: AlertHistoryEntry, userId: string): "system" | "you" | "staff" {
  if (entry.by === null) return "system";
  return entry.by === userId ? "you" : "staff";
}

/** The register URL for a view, level filter and opened row, keeping only what is set. */
export function registerHref(view: View, level: AlertLevel | null, open: number | null = null): string {
  const q = new URLSearchParams();
  if (view !== "open") q.set("view", view);
  if (level) q.set("level", level);
  if (open !== null) q.set("open", String(open));
  const s = q.toString();
  return s ? `/rassed/alerts?${s}` : "/rassed/alerts";
}

export type AcknowledgeError = "signedOut" | "forbidden" | "notFound" | "conflict" | "unavailable";

/** What a refused acknowledgement means for the person, from the API's status (0: unreachable). */
export function acknowledgeError(status: number): AcknowledgeError {
  if (status === 401) return "signedOut";
  if (status === 403) return "forbidden";
  if (status === 404) return "notFound";
  if (status === 409) return "conflict";
  return "unavailable";
}

/** The largest note the screen sends with an acknowledgement. */
export const NOTE_MAX = 500;

/** A note as sent to the API: trimmed, capped, and absent when empty. */
export function cleanNote(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const note = value.trim().slice(0, NOTE_MAX);
  return note || null;
}
