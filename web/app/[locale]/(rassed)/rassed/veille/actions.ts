"use server";

import { hasLocale } from "next-intl";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { routing } from "@/i18n/routing";
import { apiPost } from "@/lib/api";
import { parseWatchDecision, watchError, type WatchFormError } from "@/lib/watch";

export type WatchState = { error: WatchFormError | null };

/**
 * The legal administrator accepts or rejects one watch item, after reading the decision back. Accepting changes
 * nothing in the legal corpus or the rules: it only records that a person saw and kept the notice.
 */
export async function decideWatchItem(_previous: WatchState, form: FormData): Promise<WatchState> {
  const locale = hasLocale(routing.locales, form.get("locale")) ? String(form.get("locale")) : routing.defaultLocale;
  const parsed = parseWatchDecision(form);
  if (!parsed.ok) return { error: parsed.error };
  const { id, decision, note } = parsed.value;

  const result = await apiPost(`/watch/items/${id}/decision`, { decision, note });
  if (!result.ok) return { error: watchError(result.status) };

  revalidatePath(`/${locale}/rassed/veille`);
  redirect(`/${locale}/rassed/veille?done=${decision}#watch-${id}`);
}
