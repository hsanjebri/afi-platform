/**
 * Shapes and pure helpers of the guided tender preparation screen (proc_preparation, #161).
 * The server keeps nothing: the screen holds the whole state in memory and sends it back every turn. Dates, procedure,
 * steps and documents come from the API and are never computed here; this file only builds requests and picks keys.
 */
import type { Label } from "./assistant";

export const ITEMS = [
  "nature",
  "it_marker",
  "amount",
  "quantity_lots",
  "delivery_date",
  "planned_opening",
  "budget_line",
  "in_plan",
] as const;
export type Missing = (typeof ITEMS)[number];

/** As SKIPPABLE in proc_preparation/models.py: the nature, the IT marker and the amount decide the rules. */
export const SKIPPABLE: readonly Missing[] = ["quantity_lots", "delivery_date", "planned_opening", "budget_line", "in_plan"];

export const STEP_NAMES = [
  "publication",
  "commission_invitation",
  "opening",
  "evaluation",
  "approval",
  "notification",
  "j60",
  "j90",
  "j120",
] as const;
export type StepName = (typeof STEP_NAMES)[number];

/** Why a step has no date (reason_if_none in steps.py). */
export const STEP_REASONS = [
  "no_uniform_period",
  "inactive_until_afi_note",
  "no_rule_in_catalogue",
  "procedure_to_confirm",
  "planned_opening_unknown",
  "evaluation_start_unknown",
] as const;

/** Rule flags a step may carry besides the `holidays_unknown_for_year:<year>` form. */
export const STEP_FLAGS = ["to_confirm", "inactive", "fictitious", "simulated", "boundary"] as const;

/** The documents the catalogue lists (preparation_documents in rules_draft.yaml). */
export const DOC_KEYS = [
  "avis_appel_offres",
  "cahier_clauses_administratives",
  "cahier_clauses_techniques",
  "bordereau_prix_detail_estimatif",
  "termes_de_reference",
  "estimation_confidentielle",
  "inscription_plan_previsionnel",
  "engagement_credit_ligne_budgetaire",
] as const;

export const PROBLEMS = [
  "unreadable",
  "amount_ambiguous",
  "amount_too_precise",
  "amount_not_positive",
  "date_in_past",
  "delivery_before_opening",
] as const;

export type Language = "fr" | "ar";

/** As `PreparationInput`: every field the API accepts, nothing else (it refuses unknown fields). */
export interface PreparationState {
  question: string;
  language: Language;
  answering?: Missing | null;
  answer?: string | null;
  nature?: "works" | "supplies" | "services" | "studies" | null;
  it?: boolean | null;
  estimated_ttc?: string | number | null;
  quantity?: number | null;
  lots?: number | null;
  delivery_by?: string | null;
  planned_opening?: string | null;
  budget_line?: string | null;
  in_plan?: boolean | null;
  skipped?: Missing[];
}

export interface Choice {
  value: string;
  label: string;
}

export interface PreparationQuestion {
  missing: Missing;
  prompt: string;
  choices: Choice[];
  skippable: boolean;
  problem: string | null;
  problem_text: string | null;
}

export interface PreparationSentence {
  kind: string;
  text: string;
  label: Label;
  flags: string[];
  rule_id: string | null;
}

export interface PlannedStep {
  step: StepName;
  due: string | null;
  rule_id: string | null;
  label: Label;
  flags: string[];
  reason_if_none: string | null;
}

export interface DocumentItem {
  doc: string;
  title: string;
  article: string | null;
  version: string | null;
  label: Label;
  flags: string[];
}

/** As `PreparationAnswer` (the citations are shown through the sentences). */
export interface PreparationAnswer {
  outcome: "needs_input" | "prepared";
  state: PreparationState;
  question: PreparationQuestion | null;
  sentences: PreparationSentence[];
  procedure: string | null;
  committee: string | null;
  steps: PlannedStep[];
  documents: DocumentItem[];
  level: "confidential";
}

/** The word that skips an item, in the screen's language (the API reads both). */
export const SKIP_WORD: Record<Language, string> = { fr: "je ne sais pas", ar: "لا أعرف" };

/** True when `item` may be skipped; the nature, the IT marker and the amount may not. */
export function canSkip(item: Missing): boolean {
  return SKIPPABLE.includes(item);
}

/** Only the fields of `PreparationInput` survive: whatever else a state holds is dropped before sending. */
const FIELDS = [
  "question", "language", "nature", "it", "estimated_ttc", "quantity", "lots", "delivery_by", "planned_opening",
  "budget_line", "in_plan", "skipped",
] as const;

/**
 * The request for one turn: the state the API returned last, plus the item answered now and the person's words.
 * Answering an item already given is a correction: the API reads it again and keeps the rest.
 */
export function toRequest(state: PreparationState, item: Missing, answer: string): PreparationState {
  const request: Record<string, unknown> = {};
  for (const key of FIELDS) {
    const value = state[key];
    if (value !== undefined && value !== null) request[key] = value;
  }
  request.answering = item;
  request.answer = answer.trim().slice(0, 300);
  return request as unknown as PreparationState;
}

/** The request that skips `item`, or null when it cannot be skipped. */
export function skipRequest(state: PreparationState, item: Missing): PreparationState | null {
  return canSkip(item) ? toRequest(state, item, SKIP_WORD[state.language]) : null;
}

/** The request that creates the checklist: the whole state, with no item being answered. */
export function checklistRequest(state: PreparationState): PreparationState {
  const request = toRequest(state, "nature", "") as unknown as Record<string, unknown>;
  delete request.answering;
  delete request.answer;
  return request as unknown as PreparationState;
}

export function isComplete(answer: PreparationAnswer): boolean {
  return answer.outcome === "prepared";
}

/** Message key of a step name. */
export const stepLabel = (step: StepName): string => `steps.${step}`;
/** Message key of the reason a step has no date; unknown reasons fall back to a generic one. */
export const reasonKey = (reason: string): string =>
  (STEP_REASONS as readonly string[]).includes(reason) ? `reasons.${reason}` : "reasons.unknown";
/** Message key of a step or document flag; `holidays_unknown_for_year:2028` maps to its own message. */
export function flagMessage(flag: string): string | null {
  if (flag.startsWith("holidays_unknown_for_year")) return "stepFlags.holidays_unknown_for_year";
  return (STEP_FLAGS as readonly string[]).includes(flag) ? `stepFlags.${flag}` : null;
}
export const docKey = (doc: string): string =>
  (DOC_KEYS as readonly string[]).includes(doc) ? `docs.${doc}` : "docs.unknown";
export const itemKey = (item: Missing): string => `items.${item}`;
export const problemKey = (problem: string): string =>
  (PROBLEMS as readonly string[]).includes(problem) ? `problems.${problem}` : "problems.unreadable";

/** The label's message key, in the assistant's catalogue (legal / contractual / internal / recommendation). */
export const labelBadge = (label: Label): string => `labels.${label}`;

/** A date from the API (YYYY-MM-DD) as dd/mm/yyyy, or null when it is not one. */
export function dateText(iso: string | null): string | null {
  const m = iso ? /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso) : null;
  return m ? `${m[3]}/${m[2]}/${m[1]}` : null;
}

export function isPreparationAnswer(value: unknown): value is PreparationAnswer {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  if (v.outcome !== "needs_input" && v.outcome !== "prepared") return false;
  if (typeof v.state !== "object" || v.state === null) return false;
  if (!Array.isArray(v.sentences) || !Array.isArray(v.steps) || !Array.isArray(v.documents)) return false;
  return v.outcome === "prepared" || (typeof v.question === "object" && v.question !== null);
}

export type PrepareError = "invalid" | "forbidden" | "incomplete" | "unavailable";

/** What a refusal means to the screen; status 0 means the API could not be reached. */
export function prepareError(status: number): PrepareError {
  if (status === 400 || status === 422) return "invalid";
  if (status === 401 || status === 403) return "forbidden";
  if (status === 409) return "incomplete";
  return "unavailable";
}

/** Who may create the checklist draft: DRAFT_EDITORS in platform/app/access.py. */
export const CHECKLIST_ROLES = ["procurement_officer", "committee_secretariat", "director_general"] as const;

/** What the person has given so far, per item, so the screen can offer a correction of each. Values are display text. */
export function givenItems(state: PreparationState): { item: Missing; value: string }[] {
  const out: { item: Missing; value: string }[] = [];
  if (state.nature) out.push({ item: "nature", value: `natures.${state.nature}` });
  if (state.it !== undefined && state.it !== null) out.push({ item: "it_marker", value: state.it ? "yes" : "no" });
  if (state.estimated_ttc !== undefined && state.estimated_ttc !== null) {
    out.push({ item: "amount", value: `${state.estimated_ttc} TND` });
  }
  if (state.quantity && state.lots) out.push({ item: "quantity_lots", value: `${state.quantity} / ${state.lots}` });
  if (state.delivery_by) out.push({ item: "delivery_date", value: dateText(state.delivery_by) ?? state.delivery_by });
  if (state.planned_opening) {
    out.push({ item: "planned_opening", value: dateText(state.planned_opening) ?? state.planned_opening });
  }
  if (state.budget_line) out.push({ item: "budget_line", value: state.budget_line });
  if (state.in_plan !== undefined && state.in_plan !== null) out.push({ item: "in_plan", value: state.in_plan ? "yes" : "no" });
  return out;
}

/**
 * The link from the legal assistant to the guided preparation. The question travels in the URL (history, access logs),
 * so every digit is dropped first: an estimated amount typed in the question never reaches a URL. The preparation
 * asks again for whatever is missing.
 */
export function preparationHref(question: string): string {
  const text = question.replace(/[\p{Nd}\u00a0\u202f]+/gu, " ").replace(/\s+/g, " ").trim().slice(0, 300);
  return text ? `/rassed/preparation?q=${encodeURIComponent(text)}` : "/rassed/preparation";
}
