/**
 * Execution records on screen (#57, #58, #47): payments and what remains to pay, the actual delivery date a person
 * records, and the penalty letter prepared as a draft. Every amount is computed by proc_execution; the screen
 * only reads it, checks a form before sending, and names the API's refusals.
 */

/** Roles that may record a delivery (platform/app/access.py, DELIVERY_RECORDERS). */
export const DELIVERY_RECORDERS = ["procurement_officer", "technical"] as const;
/** Roles that may prepare the penalty letter draft (platform/app/access.py, DRAFT_EDITORS). */
export const LETTER_PREPARERS = ["procurement_officer", "committee_secretariat", "director_general"] as const;

export function canRecordDelivery(roles: readonly string[]): boolean {
  return roles.some((r) => (DELIVERY_RECORDERS as readonly string[]).includes(r));
}

export function canPrepareLetter(roles: readonly string[]): boolean {
  return roles.some((r) => (LETTER_PREPARERS as readonly string[]).includes(r));
}

export interface Payment {
  paid_on: string;
  amount_excl_vat: string;
}

export interface Delivery {
  id: number | null;
  contract_ref: string;
  delivered: string;
  recorded_by_name: string;
  recorded_at: string;
  note: string | null;
}

/** The figures of one penalty line that say whether the remaining payments can absorb the penalty. */
export interface Coverage {
  paid: string;
  remaining_to_pay: string;
  beyond_remaining: string;
  penalty: string;
}

/** Share of the amount already paid, 0..100, or null when the amount is not a positive number. */
export function paidShare(paid: string, amount: string): number | null {
  const p = Number(paid);
  const a = Number(amount);
  if (!Number.isFinite(p) || !Number.isFinite(a) || a <= 0) return null;
  return Math.max(0, Math.min(100, (p / a) * 100));
}

/** True when part of the penalty cannot be withheld from what is still to pay (the API's beyond_remaining > 0). */
export function uncovered(c: Pick<Coverage, "beyond_remaining">): boolean {
  return Number(c.beyond_remaining) > 0;
}

export const DELIVERY_NOTE_MAX = 2000;
const REF = /^S-\d{2}$/;
const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

export type DeliveryFormError = "contract" | "date" | "future" | "rejected" | "forbidden" | "notFound" | "unavailable";

export interface DeliveryForm {
  ref: string;
  delivered: string;
  note: string | null;
}

/** The delivery form, checked before anything is sent: a sample reference, a real past or present day, a short note. */
export function parseDeliveryForm(
  form: { get(name: string): unknown },
  today: string,
): { ok: true; value: DeliveryForm } | { ok: false; error: DeliveryFormError } {
  const ref = String(form.get("ref") ?? "");
  const delivered = String(form.get("delivered") ?? "");
  const rawNote = String(form.get("note") ?? "").trim().slice(0, DELIVERY_NOTE_MAX);
  if (!REF.test(ref)) return { ok: false, error: "contract" };
  if (!ISO_DAY.test(delivered) || Number.isNaN(Date.parse(`${delivered}T00:00:00Z`))) return { ok: false, error: "date" };
  if (delivered > today) return { ok: false, error: "future" };
  return { ok: true, value: { ref, delivered, note: rawNote === "" ? null : rawNote } };
}

/** The API's refusal as a message key. */
export function deliveryError(status: number): DeliveryFormError {
  if (status === 401 || status === 403) return "forbidden";
  if (status === 404) return "notFound";
  if (status === 409 || status === 422) return "rejected";
  return "unavailable";
}

export function isSampleRef(raw: unknown): raw is string {
  return typeof raw === "string" && REF.test(raw);
}
