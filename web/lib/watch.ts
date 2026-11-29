/**
 * Regulatory watch (#54) on screen: what the watch found on the official portal, held until the legal
 * administrator accepts or rejects it. Accepting changes nothing in the corpus or the rules; the screen only
 * reads the items and sends a person's decision.
 */

export type WatchStatus = "pending" | "accepted" | "rejected";
export type WatchDecision = "accepted" | "rejected";
export type WatchFilter = WatchStatus | "all";

export const WATCH_FILTERS: readonly WatchFilter[] = ["pending", "accepted", "rejected", "all"];

/** platform/modules/proc_watch/contract.py READER_ROLES and VALIDATOR_ROLES. */
export const WATCH_READERS = ["legal_admin", "director_general", "procurement_officer"] as const;
export const WATCH_VALIDATORS = ["legal_admin"] as const;

export function canReadWatch(roles: readonly string[]): boolean {
  return roles.some((r) => (WATCH_READERS as readonly string[]).includes(r));
}

export function canDecideWatch(roles: readonly string[]): boolean {
  return roles.some((r) => (WATCH_VALIDATORS as readonly string[]).includes(r));
}

export interface WatchSummary {
  text: string;
  created_at: string;
}

export interface WatchChange {
  field: "reference" | "published_on_text" | "title";
  value: string | null;
  seen_at: string;
}

export interface WatchItem {
  id: number;
  link: string;
  title: string;
  reference: string | null;
  published_on_text: string | null;
  published_on: string | null;
  excerpt: string | null;
  first_seen_at: string;
  status: WatchStatus;
  changes: WatchChange[];
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  summary: WatchSummary | null;
}

export interface WatchListing {
  digest: { run_id: number; finished_at: string; new_count: number } | null;
  items: WatchItem[];
}

export function parseWatchFilter(raw: unknown): WatchFilter {
  const v = Array.isArray(raw) ? raw[0] : raw;
  return typeof v === "string" && (WATCH_FILTERS as readonly string[]).includes(v) ? (v as WatchFilter) : "pending";
}

/** The API path for a filter: "all" asks without a status. */
export function watchPath(filter: WatchFilter): string {
  return filter === "all" ? "/watch/items?limit=200" : `/watch/items?status=${filter}&limit=200`;
}

export function isWatchListing(x: unknown): x is WatchListing {
  if (typeof x !== "object" || x === null) return false;
  const v = x as Record<string, unknown>;
  return Array.isArray(v.items) && (v.digest === null || typeof v.digest === "object");
}

/** Only an https link is shown as a link; anything else stays text (the item came from a scraped page). */
export function safeLink(link: string): string | null {
  try {
    const u = new URL(link);
    return u.protocol === "https:" ? u.toString() : null;
  } catch {
    return null;
  }
}

export const WATCH_NOTE_MAX = 2000;

export type WatchFormError = "invalid" | "forbidden" | "notFound" | "conflict" | "tooLong" | "notAudited" | "unavailable";

export function parseWatchDecision(form: { get(name: string): unknown }):
  | { ok: true; value: { id: number; decision: WatchDecision; note: string | null } }
  | { ok: false; error: WatchFormError } {
  const id = Number(form.get("id"));
  const decision = form.get("decision");
  const note = String(form.get("note") ?? "").trim();
  if (!Number.isInteger(id) || id <= 0) return { ok: false, error: "invalid" };
  if (decision !== "accepted" && decision !== "rejected") return { ok: false, error: "invalid" };
  if (note.length > WATCH_NOTE_MAX) return { ok: false, error: "tooLong" };
  return { ok: true, value: { id, decision, note: note === "" ? null : note } };
}

export function watchError(status: number): WatchFormError {
  if (status === 401 || status === 403) return "forbidden";
  if (status === 404) return "notFound";
  if (status === 409) return "conflict";
  if (status === 422) return "tooLong";
  if (status === 503) return "notAudited";
  return "unavailable";
}
