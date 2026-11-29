/**
 * The nine-phase contract record of a lot (#56): GET /lots/{lot_id}/record and its entries. Everything here
 * records a fact that already happened; nothing is approved, paid, released, sent or signed (BF18).
 * Amounts arrive as strings, exact to the millime, and are shown as they are.
 */
import type { Role } from "./roles";

export const PHASES = [
  "planning",
  "bids",
  "committee_sessions",
  "contract",
  "service_orders",
  "payment_statements",
  "amendments",
  "acceptances",
  "guarantees",
] as const;
export type Phase = (typeof PHASES)[number];

/** A contract with no amendment is complete (OPTIONAL_PHASES in proc_contracts). */
export const OPTIONAL_PHASES: readonly Phase[] = ["amendments"];

export const STAGES = [
  "not_planned",
  "planned",
  "tendering",
  "awarded",
  "signed",
  "in_execution",
  "provisionally_accepted",
  "finally_accepted",
  "settled",
] as const;
export type Stage = (typeof STAGES)[number];

export const ENTRY_KINDS = [
  "bid",
  "committee_session",
  "service_order",
  "payment_statement",
  "amendment",
  "acceptance",
  "guarantee",
  "guarantee_release",
] as const;
export type EntryKind = (typeof ENTRY_KINDS)[number];

/** The phase each kind of entry belongs to. */
export const KIND_PHASE: Record<EntryKind, Phase> = {
  bid: "bids",
  committee_session: "committee_sessions",
  service_order: "service_orders",
  payment_statement: "payment_statements",
  amendment: "amendments",
  acceptance: "acceptances",
  guarantee: "guarantees",
  guarantee_release: "guarantees",
};

/** The choices of each closed field, as proc_contracts declares them. */
export const CHOICES = {
  body: ["opening", "evaluation", "purchasing_commission", "markets_commission", "board"],
  opinion: ["favourable", "unfavourable", "reserved"],
  order: ["start", "stop", "resume"],
  statement: ["advance", "interim", "final"],
  acceptance: ["provisional", "final"],
  guarantee: ["bid", "performance", "retention", "advance"],
} as const;
export type ChoiceField = keyof typeof CHOICES;

export type FieldSpec =
  | { name: ChoiceField; type: "choice"; required: boolean }
  | { name: "bidder" | "number" | "reference"; type: "text"; required: boolean }
  | { name: "amount_excl_vat" | "amount"; type: "money"; required: true }
  | { name: "amount_delta"; type: "signedMoney"; required: false }
  | { name: "statement_number" | "amendment_number"; type: "count"; required: true }
  | { name: "days_delta"; type: "signedInt"; required: false }
  | { name: "with_reserves"; type: "flag"; required: false }
  | { name: "of_entry"; type: "entry"; required: true };

/** The fields each kind asks for, in the order the form shows them. */
export const KIND_FIELDS: Record<EntryKind, readonly FieldSpec[]> = {
  bid: [
    { name: "bidder", type: "text", required: true },
    { name: "amount_excl_vat", type: "money", required: true },
  ],
  committee_session: [
    { name: "body", type: "choice", required: true },
    { name: "number", type: "text", required: false },
    { name: "opinion", type: "choice", required: false },
  ],
  service_order: [
    { name: "order", type: "choice", required: true },
    { name: "number", type: "text", required: false },
  ],
  payment_statement: [
    { name: "statement", type: "choice", required: true },
    { name: "statement_number", type: "count", required: true },
    { name: "amount_excl_vat", type: "money", required: true },
  ],
  amendment: [
    { name: "amendment_number", type: "count", required: true },
    { name: "amount_delta", type: "signedMoney", required: false },
    { name: "days_delta", type: "signedInt", required: false },
  ],
  acceptance: [
    { name: "acceptance", type: "choice", required: true },
    { name: "with_reserves", type: "flag", required: false },
  ],
  guarantee: [
    { name: "guarantee", type: "choice", required: true },
    { name: "amount", type: "money", required: true },
    { name: "reference", type: "text", required: false },
  ],
  guarantee_release: [{ name: "of_entry", type: "entry", required: true }],
};

export interface PhaseStatus {
  phase: Phase;
  covered: boolean;
  source: "plan_link" | "import" | "recorded" | "none";
  entries: number;
}

export type RecordEntry = { kind: EntryKind; on: string; note?: string | null } & Record<string, unknown>;

export interface RecordedEntry {
  id: number | null;
  entry: RecordEntry;
  n: number;
  lot_label: string | null;
  phase: Phase;
  trigger: string | null;
  recorded_at: string;
  superseded_by?: number | null;
  flags?: string[];
}

export interface ContractRecord {
  lot_id: string;
  n: number;
  plan_line: { plan_n: number | null; status: "confirmed" | "proposed" | "unmatched"; object?: string | null };
  stage: Stage;
  phases: PhaseStatus[];
  missing_phases: Phase[];
  timeline: RecordedEntry[];
  original_amount: string | null;
  current_amount: string | null;
  total_paid: string;
  contract_days: number | null;
  current_days: number | null;
  outstanding_guarantees: string;
  flags: string[];
  simulated: boolean;
}

/** Who reads the record and who records in it (platform/app/access.py). */
export const RECORD_READERS: readonly Role[] = ["procurement_officer", "committee_secretariat", "director_general"];
export const ENTRY_RECORDERS: readonly Role[] = ["procurement_officer"];

export function canReadRecord(roles: readonly string[]): boolean {
  return roles.some((r) => (RECORD_READERS as readonly string[]).includes(r));
}

export function canRecordEntry(roles: readonly string[]): boolean {
  return roles.some((r) => (ENTRY_RECORDERS as readonly string[]).includes(r));
}

export type PhaseState = "covered" | "missing" | "optional" | "ahead";

/**
 * What each of the nine phases looks like on the rail: covered, missing (expected by the stage reached and not
 * there), optional (amendments, not there), or ahead (not expected yet).
 */
export function phaseStates(record: Pick<ContractRecord, "phases" | "missing_phases">): { phase: Phase; state: PhaseState; entries: number }[] {
  const byPhase = new Map(record.phases.map((p) => [p.phase, p]));
  return PHASES.map((phase) => {
    const p = byPhase.get(phase);
    const entries = p?.entries ?? 0;
    if (p?.covered) return { phase, state: "covered", entries };
    if (record.missing_phases.includes(phase)) return { phase, state: "missing", entries };
    if (OPTIONAL_PHASES.includes(phase)) return { phase, state: "optional", entries };
    return { phase, state: "ahead", entries };
  });
}

/** Current guarantees that may still be released (lodged, not corrected, not already released). */
export function releasableGuarantees(entries: readonly RecordedEntry[]): RecordedEntry[] {
  const current = entries.filter((e) => !e.superseded_by);
  const released = new Set(
    current.filter((e) => e.entry.kind === "guarantee_release").map((e) => Number(e.entry.of_entry)),
  );
  return current.filter((e) => e.entry.kind === "guarantee" && e.id !== null && !released.has(e.id));
}

export const NOTE_MAX = 500;
const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
const LOT_ID = /^\d{1,4}(\.\d{1,3})?$/;
const MONEY = /^\d{1,15}([.,]\d{1,3})?$/;
const SIGNED_MONEY = /^-?\d{1,15}([.,]\d{1,3})?$/;

export type EntryFormError =
  | "kind"
  | "date"
  | "future"
  | "field"
  | "amount"
  | "note"
  | "corrects"
  | "rejected"
  | "forbidden"
  | "readOnly"
  | "unavailable";

/** Money as the API reads it: a dot, at most three decimals (TND millimes), never a float. */
export function cleanMoney(raw: string, signed = false): string | null {
  const v = raw.replace(/\s/g, "").replace(",", ".");
  if (!(signed ? SIGNED_MONEY : MONEY).test(v)) return null;
  if (!signed && Number(v) <= 0) return null;
  return v;
}

/**
 * Checks an entry form before it reaches the API (which checks again) and builds its body: a known kind, a
 * real date not in the future, the kind's own fields, and a note plus the replaced entry for a correction.
 * `confirmed: true` is added here only because this form ends on an explicit confirmation (BF18).
 */
export function parseEntryForm(
  form: { get(name: string): unknown },
  today: string,
): { ok: true; lotId: string; body: Record<string, unknown> } | { ok: false; error: EntryFormError } {
  const get = (name: string) => String(form.get(name) ?? "").trim();
  const lotId = get("lot");
  const kind = get("kind");
  if (!LOT_ID.test(lotId) || !(ENTRY_KINDS as readonly string[]).includes(kind)) return { ok: false, error: "kind" };
  const on = get("on");
  if (!ISO_DAY.test(on) || Number.isNaN(Date.parse(`${on}T00:00:00Z`))) return { ok: false, error: "date" };
  if (on > today) return { ok: false, error: "future" };

  const body: Record<string, unknown> = { kind, on, confirmed: true };
  for (const spec of KIND_FIELDS[kind as EntryKind]) {
    const raw = get(spec.name);
    if (spec.type === "flag") {
      body[spec.name] = raw === "on" || raw === "true";
      continue;
    }
    if (raw === "") {
      if (spec.required) return { ok: false, error: spec.type === "money" ? "amount" : "field" };
      continue;
    }
    switch (spec.type) {
      case "choice":
        if (!(CHOICES[spec.name] as readonly string[]).includes(raw)) return { ok: false, error: "field" };
        body[spec.name] = raw;
        break;
      case "text":
        body[spec.name] = raw.slice(0, 120);
        break;
      case "money": {
        const m = cleanMoney(raw);
        if (m === null) return { ok: false, error: "amount" };
        body[spec.name] = m;
        break;
      }
      case "signedMoney": {
        const m = cleanMoney(raw, true);
        if (m === null) return { ok: false, error: "amount" };
        body[spec.name] = m;
        break;
      }
      case "count": {
        if (!/^\d{1,4}$/.test(raw) || Number(raw) < 1) return { ok: false, error: "field" };
        body.number = Number(raw); // statement_number / amendment_number are the API's `number`
        break;
      }
      case "signedInt":
        if (!/^-?\d{1,5}$/.test(raw)) return { ok: false, error: "field" };
        body[spec.name] = Number(raw);
        break;
      case "entry":
        if (!/^\d{1,9}$/.test(raw)) return { ok: false, error: "field" };
        body[spec.name] = Number(raw);
        break;
    }
  }

  const note = get("note").slice(0, NOTE_MAX);
  const correction = get("correction") === "true" || get("correction") === "on";
  if (correction) {
    const corrects = get("corrects");
    if (!/^\d{1,9}$/.test(corrects)) return { ok: false, error: "corrects" };
    if (note === "") return { ok: false, error: "note" };
    body.correction = true;
    body.corrects = Number(corrects);
  }
  if (note !== "") body.note = note;
  return { ok: true, lotId, body };
}

/** The API's refusal as a message key. */
export function entryError(status: number): EntryFormError {
  if (status === 422) return "rejected";
  if (status === 401 || status === 403) return "forbidden";
  if (status === 409) return "readOnly";
  return "unavailable";
}

/** The fields of an entry worth reading back, without the bookkeeping ones. */
export function entryDetails(entry: RecordEntry): [string, unknown][] {
  const skip = new Set(["kind", "on", "lot_id", "recorded_by", "confirmed", "correction", "corrects", "note", "label"]);
  return Object.entries(entry).filter(([k, v]) => !skip.has(k) && v !== null && v !== undefined && v !== "");
}
