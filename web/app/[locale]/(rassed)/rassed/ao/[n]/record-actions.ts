"use server";

import { hasLocale } from "next-intl";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { routing } from "@/i18n/routing";
import { apiPost, apiPut } from "@/lib/api";
import { entryError, parseEntryForm, type EntryFormError } from "@/lib/contract-record";
import { locationError, parseLocationForm, type LocationFormError } from "@/lib/rassed-tools";
import { parseTender } from "@/lib/save";

export type EntryState = { error: EntryFormError | null };
export type LocationState = { error: LocationFormError | null };

const localeOf = (form: FormData) =>
  hasLocale(routing.locales, form.get("locale")) ? String(form.get("locale")) : routing.defaultLocale;

/**
 * A procurement officer records one fact of the contract (an offer received, a session held, a statement…).
 * The API appends it under the session user; `confirmed: true` comes only from this confirmation form (BF18).
 * Nothing is approved, paid, released or sent.
 */
export async function recordEntry(_previous: EntryState, form: FormData): Promise<EntryState> {
  const n = parseTender(String(form.get("n") ?? ""));
  if (n === null) return { error: "kind" };
  const today = new Date().toISOString().slice(0, 10);
  const parsed = parseEntryForm(form, today);
  if (!parsed.ok) return { error: parsed.error };
  const result = await apiPost(`/lots/${encodeURIComponent(parsed.lotId)}/record/entries`, parsed.body);
  if (!result.ok) return { error: entryError(result.status) };
  const locale = localeOf(form);
  revalidatePath(`/${locale}/rassed`, "layout");
  const lot = encodeURIComponent(parsed.lotId);
  redirect(`/${locale}/rassed/ao/${n}?recorded=${lot}#record-${lot}`);
}

/**
 * A procurement officer validates or corrects where a tender is. The API appends a row; earlier validations
 * stay in the history. `confirmed: true` comes only from this confirmation form (BF18).
 */
export async function saveLocation(_previous: LocationState, form: FormData): Promise<LocationState> {
  const n = parseTender(String(form.get("n") ?? ""));
  if (n === null) return { error: "rejected" };
  const parsed = parseLocationForm(form);
  if (!parsed.ok) return { error: parsed.error };
  const result = await apiPut(`/tenders/${n}/location`, parsed.body);
  if (!result.ok) return { error: locationError(result.status) };
  const locale = localeOf(form);
  revalidatePath(`/${locale}/rassed`, "layout");
  redirect(`/${locale}/rassed/ao/${n}?located=1#location`);
}
