/**
 * Screens for backends already on main (#51 location, #52 plan-link history, legal texts, the late-penalty
 * rule, the portfolio rescue plan and its backtest, reminder and formal-notice drafts). Pure: types, role
 * checks and form parsing, tested in Node. Figures always come from the platform; nothing here computes one.
 */
import type { Role } from "./roles";

const has = (roles: readonly string[], allowed: readonly Role[]) => roles.some((r) => (allowed as readonly string[]).includes(r));

// ---- tender location (#51) and plan-link history (#52) ----

export interface TenderLocation {
  id: number | null;
  n: number;
  zone: string | null;
  governorate: string | null;
  directorate: string | null;
  proposed_zone: string | null;
  proposed_governorate: string | null;
  validated_by: string;
  validated_at: string;
  note: string | null;
}

export interface PlanLinkDecision {
  id: number | null;
  n: number;
  plan_n: number | null;
  proposed_plan_n: number | null;
  decided_by: string;
  decided_at: string;
  note: string | null;
}

/** PUT /tenders/{n}/location (platform/app/access.py). */
export const LOCATION_EDITORS: readonly Role[] = ["procurement_officer"];
export const canEditLocation = (roles: readonly string[]) => has(roles, LOCATION_EDITORS);

export const LOCATION_FIELD_MAX = 120;
export const LOCATION_NOTE_MAX = 500;

export type LocationFormError = "empty" | "tooLong" | "rejected" | "forbidden" | "readOnly" | "unavailable";

/** The body of PUT /tenders/{n}/location: at least one place, a person confirms it (BF18). */
export function parseLocationForm(
  form: { get(name: string): unknown },
): { ok: true; body: { zone: string | null; governorate: string | null; directorate: string | null; confirmed: true; note: string | null } } | { ok: false; error: LocationFormError } {
  const field = (name: string) => {
    const v = String(form.get(name) ?? "").trim();
    return v === "" ? null : v;
  };
  const zone = field("zone");
  const governorate = field("governorate");
  const directorate = field("directorate");
  const note = field("note");
  if (!zone && !governorate && !directorate) return { ok: false, error: "empty" };
  if ([zone, governorate, directorate].some((v) => v !== null && v.length > LOCATION_FIELD_MAX)) return { ok: false, error: "tooLong" };
  if (note !== null && note.length > LOCATION_NOTE_MAX) return { ok: false, error: "tooLong" };
  return { ok: true, body: { zone, governorate, directorate, confirmed: true, note } };
}

export function locationError(status: number): LocationFormError {
  if (status === 422) return "rejected";
  if (status === 401 || status === 403) return "forbidden";
  if (status === 409) return "readOnly";
  return "unavailable";
}

/** The distinct values already used for a field across all lots, for the form's suggestions. */
export function knownValues<T>(rows: readonly T[], key: keyof T): string[] {
  const set = new Set<string>();
  for (const r of rows) {
    const v = r[key];
    if (typeof v === "string" && v.trim() !== "") set.add(v.trim());
  }
  return [...set].sort((a, b) => a.localeCompare(b, "fr"));
}

/** Newest first, by the time of the decision. */
export function newestFirst<T extends { validated_at?: string; decided_at?: string; id: number | null }>(rows: readonly T[]): T[] {
  const at = (r: T) => r.validated_at ?? r.decided_at ?? "";
  return [...rows].sort((a, b) => at(b).localeCompare(at(a)) || (b.id ?? 0) - (a.id ?? 0));
}

// ---- legal texts ----

export interface LegalVersion {
  version: string;
  effective_date: string;
  published: string | null;
  label: string;
  fictitious: boolean;
  languages: Record<string, unknown>;
}
export interface LegalText {
  text_id: string;
  rank: string;
  versions: LegalVersion[];
}
export interface ArticleText {
  language: string;
  title: string;
  heading: string;
  text: string;
  source_url: string | null;
}
export interface ArticleLookup {
  text_id: string;
  article: string;
  version: string;
  effective_date: string;
  rank: string;
  label: string;
  fictitious: boolean;
  fr: ArticleText | null;
  ar: ArticleText | null;
  missing_languages: string[];
}
export interface LegalHit {
  text_id: string;
  article: string;
  version: string;
  language: string;
  label: string;
  rank: string;
  effective_date: string;
  fictitious: boolean;
  heading: string;
  excerpt: string;
  score: number;
}

export const SEARCH_MAX = 300;
// the patterns of proc_legal (TEXT_ID_PATTERN, ARTICLE_KEY_PATTERN, VERSION_PATTERN)
const TEXT_ID = /^[a-z0-9][a-z0-9-]{0,63}$/;
const ARTICLE =
  /^[1-9][0-9]{0,3}(\.[0-9]{1,3}){0,3}( (bis|ter|quater|quinquies|sexies|septies|octies|nonies|decies|undecies|duodecies|tredecies|quaterdecies|quindecies|sexdecies|septdecies|octodecies))?$/;
const VERSION = /^[a-z0-9][a-z0-9.-]{0,63}$/;

export type LegalQuery =
  | { mode: "browse" }
  | { mode: "search"; q: string; textId: string | null; allVersions: boolean }
  | { mode: "article"; textId: string; article: string; version: string | null };

/** What the legal texts page shows, from its query string; anything malformed falls back to browsing. */
export function legalQuery(params: Record<string, string | string[] | undefined>): LegalQuery {
  const one = (k: string) => {
    const v = params[k];
    return (Array.isArray(v) ? v[0] : v)?.trim() ?? "";
  };
  const text = one("text");
  const article = one("article");
  const version = one("version");
  if (text && article && TEXT_ID.test(text) && ARTICLE.test(article)) {
    return { mode: "article", textId: text, article, version: VERSION.test(version) ? version : null };
  }
  const q = one("q").slice(0, SEARCH_MAX);
  if (q !== "") return { mode: "search", q, textId: TEXT_ID.test(text) ? text : null, allVersions: one("all") === "1" };
  return { mode: "browse" };
}

/** The version in force today: the latest effective date not after today. */
export function versionInForce(text: LegalText, today: string): LegalVersion | null {
  const ok = text.versions.filter((v) => v.effective_date <= today).sort((a, b) => b.effective_date.localeCompare(a.effective_date));
  return ok[0] ?? null;
}

// ---- late penalty rule (proc_rules) ----

export interface RuleResult {
  rule_id: string;
  value: string | number | null;
  unit: string | null;
  formula: string;
  inputs: Record<string, unknown>;
  source: string;
  kind: string;
  status: string;
  flags: string[];
  simulated: boolean;
  details: { uncapped?: string; cap?: string; capped?: boolean; applies_without_prior_notice?: boolean } & Record<string, unknown>;
}

export type PenaltyInput = { amount: string; rate: string; days: string; final: string };
export type PenaltyError = "amount" | "rate" | "days" | "final";

const RATE = /^(\d{1,6}\s*\/\s*\d{1,6}|0?[.,]\d{1,6})$/;

/** The query of GET /rules/penalty, or the first field to fix. Null when the form is still empty. */
export function penaltyQuery(input: PenaltyInput): { ok: true; query: string } | { ok: false; error: PenaltyError } | null {
  const amount = input.amount.replace(/\s/g, "").replace(",", ".");
  const rate = input.rate.replace(/\s/g, "").replace(",", ".");
  const days = input.days.trim();
  const final = input.final.replace(/\s/g, "").replace(",", ".");
  if (!amount && !rate && !days && !final) return null;
  if (!/^\d{1,15}(\.\d{1,3})?$/.test(amount)) return { ok: false, error: "amount" };
  if (!RATE.test(rate) || /\/0+$/.test(rate)) return { ok: false, error: "rate" };
  if (!/^\d{1,5}$/.test(days)) return { ok: false, error: "days" };
  if (final && !/^\d{1,15}(\.\d{1,3})?$/.test(final)) return { ok: false, error: "final" };
  const q = new URLSearchParams({ amount_excl_vat: amount, daily_rate: rate, days_late: days });
  if (final) q.set("final_amount_excl_vat", final);
  return { ok: true, query: q.toString() };
}

/** How much of the cap the uncapped penalty reaches, 0 to 100, for the gauge. */
export function capShare(details: RuleResult["details"]): number | null {
  const uncapped = Number(details.uncapped);
  const cap = Number(details.cap);
  if (!Number.isFinite(uncapped) || !Number.isFinite(cap) || cap <= 0) return null;
  return Math.max(0, Math.min(100, (uncapped / cap) * 100));
}

// ---- portfolio rescue plan (GET /or/save) and backtest (GET /or/backtest) ----

export const OR_READERS: readonly Role[] = ["procurement_officer", "committee_secretariat", "director_general"];
export const canReadOr = (roles: readonly string[]) => has(roles, OR_READERS);

export interface BacktestRow {
  lot_id: string;
  n: number;
  status_at_as_of: string;
  j120: string | null;
  predicted_risk: number | null;
  predicted_simulated: boolean;
  predicted_signature_p50: string | null;
  outcome: string;
  outcome_basis: string;
  flags?: string[];
  risk_display: string;
}
export interface BacktestResult {
  as_of: string;
  truth_date: string;
  rows: BacktestRow[];
  brier_score: number | null;
  confusion: { threshold?: number; warned_expired?: number; warned_on_time?: number; missed_expired?: number; quiet_on_time?: number };
  not_open: unknown[];
  label?: string;
  run: { n_runs: number; seed: number; label?: string; assumptions: string[] };
}

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

/** The backtest date: a real past day, or a default 90 days before today. */
export function backtestDate(raw: string | string[] | undefined, today: string): string {
  const v = (Array.isArray(raw) ? raw[0] : raw)?.trim() ?? "";
  if (ISO_DAY.test(v) && !Number.isNaN(Date.parse(`${v}T00:00:00Z`)) && v < today) return v;
  const d = new Date(`${today}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - 90);
  return d.toISOString().slice(0, 10);
}

/** Share of lots the model warned about that did expire, and of expired lots it warned about. */
export function backtestRates(c: BacktestResult["confusion"]): { precision: number | null; recall: number | null } {
  const we = c.warned_expired ?? 0;
  const wo = c.warned_on_time ?? 0;
  const me = c.missed_expired ?? 0;
  return {
    precision: we + wo > 0 ? we / (we + wo) : null,
    recall: we + me > 0 ? we / (we + me) : null,
  };
}

// ---- drafts prepared from an alert or a contract (« projet à valider ») ----

/** POST /drafts/reminders and POST /execution/contracts/{ref}/formal-notice. */
export const DRAFT_PREPARERS: readonly Role[] = ["procurement_officer", "committee_secretariat", "director_general"];
export const canPrepareDraft = (roles: readonly string[]) => has(roles, DRAFT_PREPARERS);

export type PrepareError = "notEligible" | "missingData" | "notFound" | "forbidden" | "unavailable";

export function prepareError(status: number): PrepareError {
  if (status === 409) return "notEligible";
  if (status === 422) return "missingData";
  if (status === 404) return "notFound";
  if (status === 401 || status === 403) return "forbidden";
  return "unavailable";
}

/** The analysis statuses for which the platform prepares a formal notice (proc_execution FORMAL_NOTICE_STATUSES). */
export const FORMAL_NOTICE_STATUSES: readonly string[] = ["significant_delay", "critical"];
export const formalNoticeEligible = (status: string) => FORMAL_NOTICE_STATUSES.includes(status);

/** A sample contract reference as the execution module writes it. */
export const CONTRACT_REF = /^[A-Za-z0-9][A-Za-z0-9/_.-]{0,63}$/;
