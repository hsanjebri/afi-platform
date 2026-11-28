"use server";

import { hasLocale } from "next-intl";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { routing } from "@/i18n/routing";
import { apiGet, apiPost, ApiUnavailable } from "@/lib/api";
import {
  PREPARABLE,
  changedFields,
  cleanNote,
  draftError,
  isPreparable,
  parseDraftId,
  type Draft,
  type DraftError,
  type DraftWithHistory,
} from "@/lib/drafts";
import { parseTender } from "@/lib/save";

export type DraftState = { error: DraftError | null };

function localeOf(form: FormData): string {
  return hasLocale(routing.locales, form.get("locale")) ? String(form.get("locale")) : routing.defaultLocale;
}

/** A person changes the wording fields of a pending draft. Computed facts are refused by the API. */
export async function editDraft(_previous: DraftState, form: FormData): Promise<DraftState> {
  const id = parseDraftId(form.get("id"));
  if (id === null) return { error: "notFound" };
  let current: Draft;
  try {
    current = (await apiGet<DraftWithHistory>(`/drafts/${id}`)).draft;
  } catch (error) {
    if (error instanceof ApiUnavailable) return { error: draftError(error.status) };
    throw error;
  }
  const changed = changedFields(current, form);
  if (!changed.ok) return { error: changed.error };
  const result = await apiPost(`/drafts/${id}/edit`, { changes: changed.changes, note: cleanNote(form.get("note")) });
  if (!result.ok) return { error: draftError(result.status) };
  const locale = localeOf(form);
  revalidatePath(`/${locale}/rassed/projets`, "layout");
  redirect(`/${locale}/rassed/projets/${id}?done=edited`);
}

/**
 * A person validates or discards a pending draft, after a confirmation. Validating records the person's decision
 * only: Rassed sends nothing; the document is downloaded and sent by AFI's usual channel.
 */
export async function decideDraft(_previous: DraftState, form: FormData): Promise<DraftState> {
  const id = parseDraftId(form.get("id"));
  if (id === null) return { error: "notFound" };
  const decision = form.get("decision") === "discard" ? "discard" : form.get("decision") === "validate" ? "validate" : null;
  if (decision === null) return { error: "rejected" };
  const result = await apiPost(`/drafts/${id}/${decision}`, { note: cleanNote(form.get("note")) });
  if (!result.ok) return { error: draftError(result.status) };
  const locale = localeOf(form);
  revalidatePath(`/${locale}/rassed/projets`, "layout");
  redirect(`/${locale}/rassed/projets/${id}?done=${decision === "validate" ? "validated" : "discarded"}`);
}

/** Code prepares an opening checklist or opening minutes for a tender; a person reviews it next. */
export async function prepareOpening(_previous: DraftState, form: FormData): Promise<DraftState> {
  const n = parseTender(String(form.get("n") ?? ""));
  const kind = form.get("kind");
  if (n === null || !isPreparable(kind)) return { error: "notFound" };
  const result = await apiPost<Draft>(PREPARABLE[kind], { tender_n: n });
  if (!result.ok) return { error: draftError(result.status) };
  const locale = localeOf(form);
  revalidatePath(`/${locale}/rassed/projets`, "layout");
  redirect(`/${locale}/rassed/projets/${result.data.id}?done=prepared`);
}
