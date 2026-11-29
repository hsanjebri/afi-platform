"use server";

import { hasLocale } from "next-intl";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { routing } from "@/i18n/routing";
import { apiPut } from "@/lib/api";
import { parsePlanDecision, planError, type PlanFormError } from "@/lib/plan";

export type PlanState = { error: PlanFormError | null };

/**
 * A person decides which plan line a tender carries out, or that it has none. `confirmed: true` is sent only from
 * the confirmation step (BF18). The API appends the decision; earlier ones stay as history.
 */
export async function decidePlanLink(_previous: PlanState, form: FormData): Promise<PlanState> {
  const locale = hasLocale(routing.locales, form.get("locale")) ? String(form.get("locale")) : routing.defaultLocale;
  const parsed = parsePlanDecision(form);
  if (!parsed.ok) return { error: parsed.error };
  const { n, plan_n, note } = parsed.value;

  const result = await apiPut(`/tenders/${n}/plan-link`, { plan_n, confirmed: true, note });
  if (!result.ok) return { error: planError(result.status) };

  revalidatePath(`/${locale}/rassed/plan`);
  redirect(`/${locale}/rassed/plan?done=${n}#plan-${n}`);
}
