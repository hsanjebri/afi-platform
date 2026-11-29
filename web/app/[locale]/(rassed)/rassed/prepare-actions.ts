"use server";

import { hasLocale } from "next-intl";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { routing } from "@/i18n/routing";
import { apiPost } from "@/lib/api";
import { CONTRACT_REF, prepareError, type PrepareError } from "@/lib/rassed-tools";

export type PrepareState = { error: PrepareError | null };

const localeOf = (form: FormData) =>
  hasLocale(routing.locales, form.get("locale")) ? String(form.get("locale")) : routing.defaultLocale;

async function prepared(form: FormData, path: string, body: unknown): Promise<PrepareState> {
  const result = await apiPost<{ id: number }>(path, body);
  if (!result.ok) return { error: prepareError(result.status) };
  const locale = localeOf(form);
  revalidatePath(`/${locale}/rassed/projets`, "layout");
  redirect(`/${locale}/rassed/projets/${result.data.id}?done=prepared`);
}

/** Code prepares a reminder letter from a stored alert; it waits as « projet à valider ». Nothing is sent. */
export async function prepareReminder(_previous: PrepareState, form: FormData): Promise<PrepareState> {
  const id = Number(form.get("id"));
  if (!Number.isInteger(id) || id <= 0) return { error: "notFound" };
  return prepared(form, "/drafts/reminders", { alert_id: id });
}

/**
 * Code prepares the formal notice (« mise en demeure ») of a late sample contract; it waits as « projet à
 * valider ». Nothing is sent, signed or deducted. The API refuses a contract delivered or not late enough (409).
 */
export async function prepareFormalNotice(_previous: PrepareState, form: FormData): Promise<PrepareState> {
  const ref = String(form.get("ref") ?? "");
  if (!CONTRACT_REF.test(ref)) return { error: "notFound" };
  return prepared(form, `/execution/contracts/${encodeURIComponent(ref)}/formal-notice`, {});
}
