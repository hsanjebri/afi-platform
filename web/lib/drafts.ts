/**
 * The trust gate's screen (#50): drafts filled by code, marked « projet à valider », edited, validated or discarded
 * by a person. Nothing is sent from Rassed. The rules (which fields a person may word, who may decide) live in
 * proc_drafts; this file mirrors them for the screen only, and tests read proc_drafts to keep them equal.
 */

export const DRAFT_KINDS = [
  "reminder_letter",
  "penalty_letter",
  "opening_checklist",
  "opening_minutes",
  "dg_synthesis",
  "preparation_checklist",
  "weekly_brief",
  "formal_notice",
  "dalila_weekly_brief",
] as const;
export type DraftKind = (typeof DRAFT_KINDS)[number];
export const DRAFT_STATUSES = ["pending", "validated", "discarded"] as const;
export type DraftStatus = (typeof DRAFT_STATUSES)[number];
export const DRAFT_ACTIONS = ["created", "edited", "validated", "discarded"] as const;
export type DraftAction = (typeof DRAFT_ACTIONS)[number];

/** The wording a person may change, per kind (proc_drafts EDITABLE_FIELDS); everything else is computed. */
export const EDITABLE_FIELDS: Record<DraftKind, readonly string[]> = {
  reminder_letter: ["recipient", "subject", "extra_paragraph"],
  penalty_letter: ["recipient", "supplier", "subject", "extra_paragraph"],
  opening_checklist: ["observations"],
  opening_minutes: ["observations"],
  dg_synthesis: ["observations"],
  preparation_checklist: ["observations"],
  weekly_brief: ["observations"],
  formal_notice: ["recipient", "supplier", "subject", "extra_paragraph"],
  dalila_weekly_brief: ["observations"],
};

export const MAX_TEXT_LENGTH = 2000;
export const EDITOR_ROLES = ["procurement_officer", "committee_secretariat", "director_general"] as const;
export const VALIDATOR_ROLES = ["procurement_officer", "director_general"] as const;

export interface Draft {
  id: number;
  kind: DraftKind;
  target: string;
  title: string;
  fields: Record<string, unknown>;
  calculation: { name: string; version: string; inputs: Record<string, unknown>; output: unknown } | null;
  status: DraftStatus;
  label: string;
  version: number;
  created_by: string;
  created_at: string;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
}

export interface DraftEvent {
  id: number | null;
  at: string;
  action: DraftAction;
  actor: string | null;
  note: string | null;
  version: number;
}

export interface DraftWithHistory {
  draft: Draft;
  history: DraftEvent[];
}

export function isStatus(value: unknown): value is DraftStatus {
  return typeof value === "string" && (DRAFT_STATUSES as readonly string[]).includes(value);
}

/** The list's status filter from the query string: pending by default, "all" for every status. */
export function parseStatusFilter(raw: unknown): DraftStatus | "all" {
  if (raw === "all") return "all";
  return isStatus(raw) ? raw : "pending";
}

export function parseDraftId(raw: unknown): number | null {
  const s = String(raw ?? "");
  if (!/^\d{1,9}$/.test(s)) return null;
  const n = Number(s);
  return n >= 1 ? n : null;
}

export type TargetLink = { kind: "tender"; n: number } | { kind: "alert"; id: number } | { kind: "contract"; ref: string } | null;

/** Where a draft points ("tender:11", "alert:12", "contract:S-01"), to link to the matching screen. */
export function parseTarget(target: string): TargetLink {
  const [kind, value = ""] = target.split(":", 2);
  if (kind === "tender" && /^\d{1,6}$/.test(value)) return { kind: "tender", n: Number(value) };
  if (kind === "alert" && /^\d{1,9}$/.test(value)) return { kind: "alert", id: Number(value) };
  if (kind === "contract" && /^[A-Za-z0-9._-]{1,40}$/.test(value)) return { kind: "contract", ref: value };
  return null;
}

/** The screen a target opens, as a locale-less path, or null when there is none. */
export function targetHref(link: TargetLink): string | null {
  if (link === null) return null;
  if (link.kind === "tender") return `/rassed/ao/${link.n}`;
  if (link.kind === "alert") return "/rassed/alerts";
  return `/rassed/execution?ref=${encodeURIComponent(link.ref)}`;
}

export function editableFields(kind: DraftKind): readonly string[] {
  return EDITABLE_FIELDS[kind] ?? [];
}

/** The computed facts, in a stable order: everything not editable and not internal (keys starting with "_"). */
export function computedEntries(draft: Pick<Draft, "kind" | "fields">): [string, unknown][] {
  const editable = new Set(editableFields(draft.kind));
  return Object.entries(draft.fields).filter(([k]) => !editable.has(k) && !k.startsWith("_"));
}

/** A computed value as short text lines: scalars as they are, an object as its readable sentence (message,
 * description…) or else "key: value", lists one line per item. */
export function valueLines(value: unknown): string[] {
  if (value === null || value === undefined || value === "") return [];
  if (typeof value === "boolean") return [value ? "✓" : "✗"];
  if (typeof value === "string" || typeof value === "number") return [String(value)];
  if (Array.isArray(value)) return value.flatMap((item) => (typeof item === "object" && item !== null ? [inline(item)] : valueLines(item)));
  if (typeof value === "object") return [inline(value as Record<string, unknown>)];
  return [String(value)];
}

/** Fields the platform writes for people to read, best first; when an object has one, that sentence is the line. */
const READABLE_KEYS = ["message", "text", "description", "title"] as const;

/** "2026-09-17" as "17/09/2026"; anything else unchanged. */
function day(v: unknown): string {
  return typeof v === "string" && /^\d{4}-\d{2}-\d{2}$/.test(v) ? v.split("-").reverse().join("/") : String(v);
}

function inline(obj: Record<string, unknown>): string {
  const lot = typeof obj.lot === "string" ? obj.lot : null;
  for (const k of READABLE_KEYS) {
    const v = obj[k];
    if (typeof v !== "string" || v.trim() === "") continue;
    const sentence = v.trim();
    return lot && !sentence.startsWith(lot) ? `${lot} : ${sentence}` : sentence;
  }
  // a lot at risk (DG synthesis): its name, risk and J120, the figures the platform computed
  if (lot && typeof obj.risk_display === "string") {
    return [lot, obj.risk_display, obj.j120 ? `J120 ${day(obj.j120)}` : null].filter(Boolean).join(" · ");
  }
  return Object.entries(obj)
    .filter(([, v]) => v !== null && v !== undefined && v !== "")
    .map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`)
    .join(" · ");
}

/** Only the wording fields that changed, trimmed, each within the length the API allows. */
export function changedFields(
  draft: Pick<Draft, "kind" | "fields">,
  form: { get(name: string): unknown },
): { ok: true; changes: Record<string, string> } | { ok: false; error: "tooLong" | "noChange" } {
  const changes: Record<string, string> = {};
  for (const key of editableFields(draft.kind)) {
    const raw = form.get(`field:${key}`);
    if (raw === null || raw === undefined) continue;
    const value = String(raw).trim();
    if (value.length > MAX_TEXT_LENGTH) return { ok: false, error: "tooLong" };
    const before = draft.fields[key];
    if (value !== (typeof before === "string" ? before.trim() : before == null ? "" : String(before))) changes[key] = value;
  }
  return Object.keys(changes).length === 0 ? { ok: false, error: "noChange" } : { ok: true, changes };
}

export function cleanNote(raw: unknown): string | null {
  const s = String(raw ?? "").trim().slice(0, MAX_TEXT_LENGTH);
  return s === "" ? null : s;
}

export type DraftError = "noChange" | "tooLong" | "rejected" | "forbidden" | "notFound" | "unavailable";

export function draftError(status: number): DraftError {
  if (status === 422 || status === 409) return "rejected";
  if (status === 401 || status === 403) return "forbidden";
  if (status === 404) return "notFound";
  return "unavailable";
}

export function canEdit(roles: readonly string[]): boolean {
  return roles.some((r) => (EDITOR_ROLES as readonly string[]).includes(r));
}

export function canDecide(roles: readonly string[]): boolean {
  return roles.some((r) => (VALIDATOR_ROLES as readonly string[]).includes(r));
}

/** Opening drafts a person can prepare for a tender from the list (POST /drafts/opening-*). */
export const PREPARABLE = { opening_checklist: "/drafts/opening-checklists", opening_minutes: "/drafts/opening-minutes" } as const;
export type Preparable = keyof typeof PREPARABLE;

export function isPreparable(value: unknown): value is Preparable {
  return typeof value === "string" && value in PREPARABLE;
}

/** The rule catalogue writes its `source` in English; these are the same sources for a reader, per locale. */
const SOURCE_TEXT: Record<string, { fr: string; ar: string }> = {
  "Tracking sheet: J120 = opening + 1 + 120 days": {
    fr: "Fichier de suivi AFI : J120 = ouverture des plis + 1 + 120 jours",
    ar: "ملف المتابعة للوكالة: J120 = تاريخ فتح العروض + 1 + 120 يوما",
  },
  "Tracking sheet: '15 jours de dépouillement' = sent for evaluation + 15 days": {
    fr: "Fichier de suivi AFI : « 15 jours de dépouillement » = envoi en évaluation + 15 jours",
    ar: "ملف المتابعة للوكالة: « 15 يوما للفرز » = تاريخ الإحالة على التقييم + 15 يوما",
  },
  "Tracking sheet: 'Une autorisation de la DG est requise' = Oui when evaluation > 15 days": {
    fr: "Fichier de suivi AFI : « Une autorisation de la DG est requise » = Oui quand l’évaluation dépasse 15 jours",
    ar: "ملف المتابعة للوكالة: « يتطلب ترخيص الإدارة العامة » = نعم إذا تجاوز التقييم 15 يوما",
  },
  "Procurement decree: article and version to confirm": {
    fr: "Décret des marchés publics : article et version à confirmer",
    ar: "أمر الصفقات العمومية: الفصل والصيغة في انتظار التأكيد",
  },
  "AFI spec / practice: list to confirm with AFI (article per document)": {
    fr: "Cahier des charges et pratique de l’AFI : liste à confirmer avec l’AFI (article par pièce)",
    ar: "كراس شروط الوكالة وممارستها: قائمة في انتظار التأكيد مع الوكالة (فصل لكل وثيقة)",
  },
};

/** A rule source in the reader's language; « Art. 53 (amended version) » keeps its number. Unknown text stays as is. */
export function sourceText(source: string, locale: "fr" | "ar"): string {
  const known = SOURCE_TEXT[source];
  if (known) return known[locale];
  const art = /^Art\.\s*(\d+)(?:\s*\((.+)\))?$/.exec(source.trim());
  if (!art) return source;
  const note = art[2];
  const noteText =
    note === "amended version"
      ? locale === "ar" ? "الصيغة المنقحة" : "version modifiée"
      : note === "as quoted in the AFI spec, section IV"
        ? locale === "ar" ? "كما ورد في كراس شروط الوكالة، الباب الرابع" : "tel que cité dans le cahier des charges de l’AFI, section IV"
        : note;
  const head = locale === "ar" ? `الفصل ${art[1]}` : `Article ${art[1]}`;
  return noteText ? `${head} (${noteText})` : head;
}
