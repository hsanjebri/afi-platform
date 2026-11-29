/**
 * Shapes for the legal assistant screen (proc_legal_assistant): types, the question check and the
 * error mapping. Pure: facts, labels and flags come from the API and are never altered here.
 */
import type { Role } from "./roles";
import { logicalOrder } from "@/lib/arabic-order";

export type Label = "legal" | "contractual" | "internal" | "recommendation";
export type Flag = "to_confirm" | "inactive" | "fictitious" | "simulated" | "boundary";
export type SentenceKind =
  | "amount"
  | "category"
  | "procedure"
  | "committee"
  | "invitation"
  | "citation"
  | "article"
  | "search_hit"
  | "search_unavailable"
  | "search_empty"
  | "tender_status"
  | "tender_nature"
  | "tender_j120"
  | "tender_legal_end"
  | "tender_days_left"
  | "tender_risk";
export type VersionBasis = "confirmed" | "corpus_unconfirmed" | "not_loaded";
export type Language = "fr" | "ar";

/** As `Sentence` in platform/modules/proc_legal_assistant/models.py. */
export interface Sentence {
  kind: SentenceKind;
  text: string;
  label: Label;
  flags: Flag[];
  rule_id: string | null;
}

/** As `Citation`. */
export interface Citation {
  rule_id: string | null;
  text_id: string | null;
  title: string | null;
  article: string;
  version: string | null;
  version_basis: VersionBasis;
  effective_date: string | null;
  label: Label;
  rule_status: "active" | "to_confirm" | "inactive";
  fictitious: boolean;
  language: Language;
  excerpt: string | null;
}

/** As `AnswerConflict`: the raw flag (kept for traceability) and its code-written caption. */
export interface ConflictFlag {
  kind: "citation_missing" | "offer_validity" | "nature";
  subject: string;
  source_a: string;
  source_b: string;
  caption: string;
}

/** As `SelectedNote`. */
export interface SelectedNote {
  id: string;
  label: Label;
  text: string;
}

/** As `AssistantAnswer`. */
export interface AssistantAnswer {
  outcome: "answered" | "needs_input";
  reason: string | null;
  language: Language;
  sections: ("procedure" | "article" | "search" | "tender")[];
  sentences: Sentence[];
  citations: Citation[];
  conflicts: ConflictFlag[];
  notes: SelectedNote[];
  notes_status: "selected" | "none" | "unavailable" | "not_requested";
  remarks: string[];
  prompt: string | null;
  fictitious_corpus: boolean;
  level: "confidential";
  conversation_id?: string | null;
  /** Read-only hint: the guided preparation exists for this request (#161). */
  suggest?: "preparation" | null;
}

/** The shape of a conversation id issued by the API (CONVERSATION_ID_PATTERN in proc_conversation). */
export const CONVERSATION_ID_PATTERN = /^[A-Za-z0-9_-]{22}$/;

/** A conversation id when `raw` has the issued shape, else null. */
export function conversationIdOf(raw: unknown): string | null {
  return typeof raw === "string" && CONVERSATION_ID_PATTERN.test(raw) ? raw : null;
}

/** The id to hold after an answer: the one the API returned, or none when it returned none. */
export function nextConversationId(_previous: string | null, answer: { conversation_id?: unknown }): string | null {
  return conversationIdOf(answer.conversation_id);
}

/** The longest question the API accepts (QUESTION_MAX in proc_legal_assistant/models.py). */
export const QUESTION_MAX = 2000;

/** Who may ask: the roles of READ_TENDERS in platform/app/access.py. */
export const ASSISTANT_ROLES: readonly Role[] = [
  "procurement_officer",
  "committee_secretariat",
  "evaluation_member",
  "technical",
  "finance",
  "director_general",
];

export function canAsk(roles: readonly Role[]): boolean {
  return roles.some((r) => ASSISTANT_ROLES.includes(r));
}

/** A tender or lot number from a form field; null unless it is a positive integer. */
export function parsePositiveInt(raw: unknown): number | null {
  if (typeof raw !== "string" || !/^[1-9]\d{0,9}$/.test(raw.trim())) return null;
  return Number(raw.trim());
}

/** The question to send (trimmed), or why it cannot be sent. Length is counted in characters, as the API does. */
export function cleanQuestion(raw: unknown): string | "empty" | "too_long" {
  if (typeof raw !== "string") return "empty";
  const q = logicalOrder(raw.trim());
  if (q === "") return "empty";
  if ([...q].length > QUESTION_MAX) return "too_long";
  return q;
}

export type AskError = "invalid" | "forbidden" | "unavailable";

/** What a refused question means to the screen; status 0 means the API could not be reached. */
export function askError(status: number): AskError {
  if (status === 400 || status === 422) return "invalid";
  if (status === 401 || status === 403) return "forbidden";
  return "unavailable";
}

export const labelKey = (label: Label): string => `labels.${label}`;
export const flagKey = (flag: Flag): string => `flags.${flag}`;
export const basisKey = (basis: VersionBasis): string => `basis.${basis}`;

const LABELS: readonly string[] = ["legal", "contractual", "internal", "recommendation"];

/** True when a parsed response has the shape of an answer (checked before the screen renders it). */
export function isAnswer(value: unknown): value is AssistantAnswer {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  if (v.outcome !== "answered" && v.outcome !== "needs_input") return false;
  for (const k of ["sentences", "citations", "conflicts", "notes"]) if (!Array.isArray(v[k])) return false;
  return (v.sentences as unknown[]).every((s) => {
    const o = s as Record<string, unknown> | null;
    return (
      typeof o === "object" &&
      o !== null &&
      typeof o.text === "string" &&
      typeof o.label === "string" &&
      LABELS.includes(o.label) &&
      Array.isArray(o.flags)
    );
  });
}

export interface AnswerView {
  sentences: { text: string; labelKey: string; flagKeys: string[] }[];
  citations: { article: string; version: string | null }[];
  /** Captions only: the raw subject and sources are never shown. */
  conflicts: string[];
  /** Notes are a section of their own, apart from the facts. */
  notes: { id: string; text: string; labelKey: string }[];
  showNotesUnavailable: boolean;
}

/** What the screen shows for an answered question: the keys and texts, decided here so they can be tested. */
export function answerView(a: AssistantAnswer): AnswerView {
  return {
    sentences: a.sentences.map((s) => ({ text: s.text, labelKey: labelKey(s.label), flagKeys: s.flags.map(flagKey) })),
    citations: a.citations.map((c) => ({ article: c.article, version: c.version })),
    conflicts: a.conflicts.map((c) => c.caption),
    notes: a.notes.map((n) => ({ id: n.id, text: n.text, labelKey: labelKey(n.label) })),
    showNotesUnavailable: a.notes.length === 0 && a.notes_status === "unavailable",
  };
}
