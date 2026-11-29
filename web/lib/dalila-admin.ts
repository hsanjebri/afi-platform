import type { Role } from "./roles";

/**
 * Pure helpers of the Dalila admin console (#39): the limits the API enforces, mirrored so the form can say so before
 * a send; the refusal codes the API answers; masking of a site key; and who sees which part. The API stays the
 * authority on all of it: nothing here decides a fact, a threshold or a score.
 */

/** Mirrors `MAX_*` in platform/modules/dalila_data/contract.py (tests/dalila-admin.test.ts pins the values). */
export const QUESTION_MAX = 300;
export const ANSWER_MAX = 4000;
export const KEYWORDS_MAX = 20;
export const KEYWORD_MAX = 50;

export const TABS = ["learning", "knowledge", "urls", "engines", "channels"] as const;
export type Tab = (typeof TABS)[number];

/** The tab named by `?tab=`; anything else opens the first one. */
export function parseTab(value: unknown): Tab {
  const raw = Array.isArray(value) ? value[0] : value;
  return (TABS as readonly string[]).includes(raw as string) ? (raw as Tab) : "learning";
}

export type EditReason =
  | "personal_data"
  | "empty"
  | "too_long"
  | "invalid_actor"
  | "unknown_entry"
  | "unknown_edit"
  | "already_undone";

export type ErrorCode = EditReason | "forbidden" | "unavailable" | "unknown";

const REASONS: readonly string[] = [
  "personal_data",
  "empty",
  "too_long",
  "invalid_actor",
  "unknown_entry",
  "unknown_edit",
  "already_undone",
];

/** The reason code of a refused request body (`{detail: {reason}}`), or null. */
export function reasonOf(body: unknown): EditReason | null {
  const detail = (body as { detail?: { reason?: unknown } } | null)?.detail;
  const reason = detail?.reason;
  return typeof reason === "string" && REASONS.includes(reason) ? (reason as EditReason) : null;
}

/** What the screen says for a status the API answered without a reason code. */
export function errorForStatus(status: number): ErrorCode {
  if (status === 0 || status >= 500) return "unavailable";
  if (status === 401 || status === 403) return "forbidden";
  return "unknown";
}

/** Keywords typed one per line or separated by commas: trimmed, blanks dropped, order kept. */
export function parseKeywords(text: string): string[] {
  return text
    .split(/[\n,،]/)
    .map((word) => word.trim())
    .filter((word) => word !== "");
}

export interface EditDraft {
  entryId: string;
  question: string;
  answer: string;
  keywords: string[];
}

export type Checked = { ok: true; value: EditDraft } | { ok: false; reason: "empty" | "too_long" | "unknown_entry" };

/** Count of characters as the API counts them (code points, after trimming). */
function size(text: string): number {
  return [...text.trim()].length;
}

/** The same bounds as the API, checked before a send. Anything it accepts the API may still refuse (personal data). */
export function checkEdit(draft: { entryId: string; question: string; answer: string; keywords: string[] }): Checked {
  const entryId = draft.entryId.trim();
  if (!/^[0-9]+$/.test(entryId)) return { ok: false, reason: "unknown_entry" };
  for (const [text, max] of [
    [draft.question, QUESTION_MAX],
    [draft.answer, ANSWER_MAX],
  ] as const) {
    if (size(text) === 0) return { ok: false, reason: "empty" };
    if (size(text) > max) return { ok: false, reason: "too_long" };
  }
  if (draft.keywords.length > KEYWORDS_MAX) return { ok: false, reason: "too_long" };
  for (const word of draft.keywords) {
    if (size(word) === 0) return { ok: false, reason: "empty" };
    if (size(word) > KEYWORD_MAX) return { ok: false, reason: "too_long" };
  }
  return {
    ok: true,
    value: {
      entryId,
      question: draft.question.trim(),
      answer: draft.answer.trim(),
      keywords: draft.keywords.map((word) => word.trim()),
    },
  };
}

/** Characters left under a limit (negative when over), for the counter beside a field. */
export function remaining(text: string, max: number): number {
  return max - size(text);
}

/** Site keys look like `dlw_<12 hex>_<secret>`. Only the public id survives masking, never a character of the secret. */
export function maskKey(key: string): string {
  const parts = key.split("_");
  if (parts.length < 3 || parts[0] !== "dlw") return "••••";
  return `${parts[0]}_${parts[1]}_••••••••`;
}

/** The answer of an issue call: the full key (shown once) and its record. */
export interface IssuedKey {
  key: string;
  record: SiteKey;
}

export function isIssuedKey(value: unknown): value is IssuedKey {
  const v = value as Partial<IssuedKey> | null;
  return typeof v?.key === "string" && typeof v.record === "object" && v.record !== null;
}

/** Every field the API lists for a key: there is no secret among them (the API test pins that). */
export interface SiteKey {
  key_id: string;
  site: string;
  allowed_origins: string[];
  rate_limit_per_minute: number;
  legacy_origin_only: boolean;
  issued_at: string;
  issued_by: string;
  revoked_at: string | null;
  revoked_by: string | null;
}

export function keyState(key: SiteKey): "active" | "revoked" {
  return key.revoked_at === null ? "active" : "revoked";
}

/** One origin per line (or comma separated), blanks dropped. */
export function parseOrigins(text: string): string[] {
  return text
    .split(/[\n,]/)
    .map((origin) => origin.trim())
    .filter((origin) => origin !== "");
}

/** Who may do what in the console. The API refuses the rest with 403; this only hides what would be refused. */
export function canUseConsole(roles: readonly Role[]): boolean {
  return roles.includes("dalila_admin") || roles.includes("afi_agent");
}
export function canEditKnowledge(roles: readonly Role[]): boolean {
  return canUseConsole(roles);
}
export function canUndoLearning(roles: readonly Role[]): boolean {
  return canUseConsole(roles);
}
/** Keys are higher risk: only a Dalila administrator issues or revokes one; an AFI agent reads the list. */
export function canManageKeys(roles: readonly Role[]): boolean {
  return roles.includes("dalila_admin");
}

export interface Synonym {
  id: number;
  term: string;
  concept: { kind: "governorate" | "zone"; code: number };
  status: "staged" | "published" | "rejected" | "withdrawn";
  conversations: number;
  dates: number;
  consistency: string;
  published_on: string | null;
  withdrawn_at: string | null;
  withdrawn_by: string | null;
}

/** Only a published synonym can be undone. */
export function canUndoSynonym(synonym: Pick<Synonym, "status">): boolean {
  return synonym.status === "published";
}

export interface KnowledgeEdit {
  edit_id: string;
  entry_id: string;
  question: string;
  answer: string;
  keywords: string[];
  by: string;
  at: string;
  undone: boolean;
  undone_by: string | null;
  undone_at: string | null;
}

export interface SourceStatus {
  id: string;
  url: string;
  kind: string;
  title: string;
  active: boolean;
  retrieval_state: string;
  last_outcome: string | null;
  last_reason: string | null;
  last_http_status: number | null;
  last_run_at: string | null;
  consecutive_failures: number;
}

export interface EngineStatus {
  task: string;
  operation: string;
  model: string;
  provider: string;
  configured: boolean;
  local_only: boolean;
}

export interface OntologySummary {
  loaded: boolean;
  sha256: string | null;
  classes: number;
  individuals: number;
  individuals_by_class: Record<string, number>;
}

/** The state a server action hands back to its form. Lives here: a "use server" file may export only async functions. */
export type ActionState = { done: boolean; error: ErrorCode | null; issued?: IssuedKey | null };

export const INITIAL: ActionState = { done: false, error: null, issued: null };
