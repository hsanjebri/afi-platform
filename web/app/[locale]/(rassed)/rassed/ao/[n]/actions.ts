"use server";

import { hasLocale } from "next-intl";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { routing } from "@/i18n/routing";
import { apiPost } from "@/lib/api";
import { parseTender } from "@/lib/save";
import { parseStepForm, stepError, type StepFormError } from "@/lib/tender-file";

export type StepState = { error: StepFormError | null };

/**
 * A person records one completed step for a lot. The API records it under the session user, recomputes the
 * lot's status and J-milestones, and keeps an append-only trace. `confirmed: true` is sent only from this
 * confirmation form: the person has seen the step and the date (BF18). Nothing is sent to anyone.
 */
export async function recordStep(_previous: StepState, form: FormData): Promise<StepState> {
  const locale = hasLocale(routing.locales, form.get("locale")) ? String(form.get("locale")) : routing.defaultLocale;
  const n = parseTender(String(form.get("n") ?? ""));
  if (n === null) return { error: "step" };
  const today = new Date().toISOString().slice(0, 10);
  const parsed = parseStepForm(form, today);
  if (!parsed.ok) return { error: parsed.error };
  const { lotId, step, on, correction, note } = parsed.value;

  const result = await apiPost(`/lots/${encodeURIComponent(lotId)}/events`, {
    step,
    on,
    confirmed: true,
    correction,
    note,
  });
  if (!result.ok) return { error: stepError(result.status) };

  revalidatePath(`/${locale}/rassed`, "layout");
  redirect(`/${locale}/rassed/ao/${n}?done=${encodeURIComponent(lotId)}#lot-${encodeURIComponent(lotId)}`);
}
