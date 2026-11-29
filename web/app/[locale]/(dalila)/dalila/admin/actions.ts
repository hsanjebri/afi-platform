"use server";

import { revalidatePath } from "next/cache";
import { apiPostReason, type ReasonResult } from "@/lib/api";
import {
  checkEdit,
  errorForStatus,
  isIssuedKey,
  parseKeywords,
  parseOrigins,
  reasonOf,
  type ActionState,
} from "@/lib/dalila-admin";

function failure<T>(result: Extract<ReasonResult<T>, { ok: false }>): ActionState {
  // 202 is not a failure of the call (see `audit_pending`), but it is not an `ok` response either way
  return { done: false, error: reasonOf(result.body) ?? errorForStatus(result.status) };
}

function text(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
}

/**
 * A person corrects a knowledge entry. The bounds are checked here first for a quick answer, then by the API, which
 * also refuses personal data. The API records the edit under the signed-in person: nothing is sent anywhere (BF18).
 */
export async function saveKnowledgeEdit(_previous: ActionState, form: FormData): Promise<ActionState> {
  const checked = checkEdit({
    entryId: text(form, "entry_id"),
    question: text(form, "question"),
    answer: text(form, "answer"),
    keywords: parseKeywords(text(form, "keywords")),
  });
  if (!checked.ok) return { done: false, error: checked.reason };
  const { entryId, question, answer, keywords } = checked.value;
  const result = await apiPostReason("/dalila/knowledge/edits", { entry_id: entryId, question, answer, keywords });
  if (!result.ok) return failure(result);
  revalidatePath("/[locale]/dalila/admin", "page");
  return { done: true, error: null };
}

export async function undoKnowledgeEdit(_previous: ActionState, form: FormData): Promise<ActionState> {
  const id = encodeURIComponent(text(form, "edit_id"));
  const result = await apiPostReason(`/dalila/knowledge/edits/${id}/undo`, {});
  if (!result.ok) return failure(result);
  revalidatePath("/[locale]/dalila/admin", "page");
  return { done: true, error: null };
}

export async function undoSynonym(_previous: ActionState, form: FormData): Promise<ActionState> {
  const id = Number.parseInt(text(form, "synonym_id"), 10);
  if (!Number.isSafeInteger(id) || id < 1) return { done: false, error: "unknown" };
  const result = await apiPostReason(`/dalila/learning/synonyms/${id}/undo`, {});
  if (!result.ok) return failure(result);
  revalidatePath("/[locale]/dalila/admin", "page");
  return { done: true, error: null };
}

/** The full key is in the answer once; it is handed to the screen and to nothing else (never revalidated, never kept). */
export async function issueKey(_previous: ActionState, form: FormData): Promise<ActionState> {
  const site = text(form, "site").trim();
  const origins = parseOrigins(text(form, "origins"));
  if (site === "" || origins.length === 0) return { done: false, error: "empty" };
  const limit = text(form, "rate_limit").trim();
  const body: Record<string, unknown> = { site, allowed_origins: origins };
  if (limit !== "") body.rate_limit_per_minute = Number.parseInt(limit, 10);
  const result = await apiPostReason<unknown>("/dalila/widget/keys", body);
  if (!result.ok) return failure(result);
  if (!isIssuedKey(result.data)) return { done: false, error: "unavailable" };
  revalidatePath("/[locale]/dalila/admin", "page");
  return { done: true, error: null, issued: result.data };
}

export async function revokeKey(_previous: ActionState, form: FormData): Promise<ActionState> {
  const id = encodeURIComponent(text(form, "key_id"));
  const result = await apiPostReason(`/dalila/widget/keys/${id}/revoke`, {});
  if (!result.ok) return failure(result);
  revalidatePath("/[locale]/dalila/admin", "page");
  return { done: true, error: null };
}
