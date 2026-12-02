/**
 * The tender file (#53): one tender's lots, their step dates, J-milestones, risk, alerts, event log and drafts.
 * Every date and deadline comes from the platform (proc_contracts computes the status and J60 / J90 / J120 from
 * the recorded dates); this file only orders them and checks a step form before it is sent. A person confirms
 * every recorded step (BF18): the API refuses an unconfirmed one.
 */

import type { TenderStatus } from "@/lib/dashboard";

/** Every date a person can record, in procedure order (proc_contracts EVENT_ORDER). */
export const EVENT_STEPS = [
  "tuneps_insertion",
  "opening",
  "sent_for_evaluation",
  "evaluation_report",
  "commission_submission",
  "commission_file_complete",
  "board_date",
  "signature_date",
] as const;
export type EventStep = (typeof EVENT_STEPS)[number];

/** The J-milestones proc_contracts computes from the opening date. */
export const MILESTONE_KEYS = ["j60", "j90", "j120_minus_45", "j120"] as const;
export type MilestoneKey = (typeof MILESTONE_KEYS)[number];

export const NOTE_MAX = 500;

export interface FileLot {
  id: string;
  n: number;
  lot_index: number | null;
  lot: string | null;
  reference: string | null;
  object: string | null;
  kind: string | null;
  nature: string | null;
  status: TenderStatus;
  days_left_to_j120: number | null;
  board_after_j120: boolean;
  zone: string | null;
  governorate: string | null;
  directorate: string | null;
  j60: string | null;
  j90: string | null;
  j120: string | null;
  j120_minus_45: string | null;
  tuneps_insertion: string | null;
  opening: string | null;
  sent_for_evaluation: string | null;
  evaluation_report: string | null;
  commission_submission: string | null;
  commission_file_complete: string | null;
  board_date: string | null;
  signature_date: string | null;
}

export interface RecordedEvent {
  id: number | null;
  lot_id: string;
  step: EventStep;
  on: string;
  previous: string | null;
  recorded_by: string;
  recorded_at: string;
  correction: boolean;
  note: string | null;
  status_before: TenderStatus;
  status_after: TenderStatus;
  flags: string[];
}

export interface FileDraft {
  id: number;
  kind: string;
  target: string;
  title: string;
  status: "pending" | "validated" | "discarded";
  version: number;
  created_at: string;
}

/** The API sends datetimes for step dates; the screen works on the calendar day. */
export function day(value: string | null | undefined): string | null {
  return value ? value.slice(0, 10) : null;
}

/** The lots of tender `n`, in lot order. */
export function lotsOf(all: readonly FileLot[], n: number): FileLot[] {
  return all.filter((l) => l.n === n).sort((a, b) => (a.lot_index ?? 0) - (b.lot_index ?? 0));
}

export interface StepRow {
  step: EventStep;
  on: string | null;
  /** The first step without a date: the one the lot is waiting for. */
  next: boolean;
}

/** Each step of a lot with its date; the first undated step is marked as next (none once the contract is signed). */
export function stepRows(lot: FileLot): StepRow[] {
  let seenNext = lot.status === "signed" || lot.status === "unsuccessful";
  return EVENT_STEPS.map((step) => {
    const on = day(lot[step]);
    const next = !seenNext && on === null;
    if (next) seenNext = true;
    return { step, on, next };
  });
}

/** The step a person most likely records next: the first one without a date, else the last step. */
export function suggestedStep(lot: FileLot): EventStep {
  return stepRows(lot).find((r) => r.next)?.step ?? "signature_date";
}

export interface MilestoneRow {
  key: MilestoneKey;
  on: string | null;
  /** Days from `today` to the milestone; negative once passed. */
  daysLeft: number | null;
}

const DAY_MS = 86_400_000;

/** Today's calendar day at AFI (Africa/Tunis), as YYYY-MM-DD: every day count on the screens starts here. */
export function tunisToday(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Tunis", year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
}

export function daysBetween(fromIso: string, toIso: string): number {
  return Math.round((Date.parse(`${toIso}T00:00:00Z`) - Date.parse(`${fromIso}T00:00:00Z`)) / DAY_MS);
}

export function milestoneRows(lot: FileLot, today: string): MilestoneRow[] {
  return MILESTONE_KEYS.map((key) => {
    const on = day(lot[key]);
    return { key, on, daysLeft: on === null ? null : daysBetween(today, on) };
  });
}

/** Events newest first (recorded time, then id). */
export function orderEvents(events: readonly RecordedEvent[]): RecordedEvent[] {
  return [...events].sort((a, b) => b.recorded_at.localeCompare(a.recorded_at) || (b.id ?? 0) - (a.id ?? 0));
}

/** The draft target proc_drafts uses for a tender's opening drafts. */
export function draftTarget(n: number): string {
  return `tender:${n}`;
}

export type StepFormError = "step" | "date" | "future" | "note" | "rejected" | "forbidden" | "readOnly" | "unavailable";

export interface StepForm {
  lotId: string;
  step: EventStep;
  on: string;
  correction: boolean;
  note: string | null;
}

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
const LOT_ID = /^\d{1,4}(\.\d{1,3})?$/;

/**
 * Checks a step form before it reaches the API (which checks again): a known step, a real date not in the
 * future, and a note when the person corrects a date already recorded.
 */
export function parseStepForm(
  form: { get(name: string): unknown },
  today: string,
): { ok: true; value: StepForm } | { ok: false; error: StepFormError } {
  const lotId = String(form.get("lot") ?? "");
  const step = String(form.get("step") ?? "");
  const on = String(form.get("on") ?? "");
  const correction = form.get("correction") === "on" || form.get("correction") === "true";
  const rawNote = String(form.get("note") ?? "").trim().slice(0, NOTE_MAX);
  const note = rawNote === "" ? null : rawNote;
  if (!LOT_ID.test(lotId) || !(EVENT_STEPS as readonly string[]).includes(step)) return { ok: false, error: "step" };
  if (!ISO_DAY.test(on) || Number.isNaN(Date.parse(`${on}T00:00:00Z`))) return { ok: false, error: "date" };
  if (on > today) return { ok: false, error: "future" };
  if (correction && note === null) return { ok: false, error: "note" };
  return { ok: true, value: { lotId, step: step as EventStep, on, correction, note } };
}

/** The API's refusal as a message key. */
export function stepError(status: number): StepFormError {
  if (status === 422) return "rejected";
  if (status === 401 || status === 403) return "forbidden";
  if (status === 409) return "readOnly";
  return "unavailable";
}

/** Roles that may record a step (platform/app/access.py, POST /lots/{lot_id}/events). */
export const STEP_RECORDERS = ["procurement_officer", "committee_secretariat"] as const;

export function canRecord(roles: readonly string[]): boolean {
  return roles.some((r) => (STEP_RECORDERS as readonly string[]).includes(r));
}
