"use server";

import { hasLocale } from "next-intl";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { routing } from "@/i18n/routing";
import { apiPost } from "@/lib/api";
import { deliveryError, isSampleRef, parseDeliveryForm, type DeliveryFormError } from "@/lib/execution-records";

export type DeliveryState = { error: DeliveryFormError | null };
export type LetterState = { error: DeliveryFormError | null };

function localeOf(form: FormData): string {
  return hasLocale(routing.locales, form.get("locale")) ? String(form.get("locale")) : routing.defaultLocale;
}

/**
 * A person records the actual delivery date of a sample contract. `confirmed: true` is sent only from the
 * confirmation step, after the date was read back in words (BF18). The API recomputes the penalty line.
 */
export async function recordDelivery(_previous: DeliveryState, form: FormData): Promise<DeliveryState> {
  const locale = localeOf(form);
  const today = new Date().toISOString().slice(0, 10);
  const parsed = parseDeliveryForm(form, today);
  if (!parsed.ok) return { error: parsed.error };
  const { ref, delivered, note } = parsed.value;

  const result = await apiPost(`/execution/contracts/${encodeURIComponent(ref)}/deliveries`, {
    delivered,
    confirmed: true,
    note,
  });
  if (!result.ok) return { error: deliveryError(result.status) };

  revalidatePath(`/${locale}/rassed/execution`);
  redirect(`/${locale}/rassed/execution?ref=${encodeURIComponent(ref)}&done=delivery#exec-records`);
}

/**
 * Prepare the penalty letter for a contract: a draft « projet à valider » in the trust gate. Nothing is sent and
 * nothing is withheld; the person then opens the draft to validate or discard it.
 */
export async function preparePenaltyLetter(_previous: LetterState, form: FormData): Promise<LetterState> {
  const locale = localeOf(form);
  const ref = form.get("ref");
  if (!isSampleRef(ref)) return { error: "contract" };

  const result = await apiPost<{ id: number }>(`/execution/contracts/${encodeURIComponent(ref)}/penalty-letter`, {});
  if (!result.ok) return { error: deliveryError(result.status) };

  revalidatePath(`/${locale}/rassed/projets`);
  redirect(`/${locale}/rassed/projets/${result.data.id}?done=prepared`);
}
