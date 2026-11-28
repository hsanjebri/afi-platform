"use server";

import { hasLocale } from "next-intl";
import { redirect } from "next/navigation";
import { routing } from "@/i18n/routing";
import { acknowledgeError, cleanNote, parseId, parseLevel, parseView, registerHref, type AcknowledgeError } from "@/lib/alerts";
import { apiPost } from "@/lib/api";

export type AcknowledgeState = { error: AcknowledgeError | null };

/**
 * A person acknowledges one alert. The API records it under the session user; only the alert's
 * status and history change: nothing is sent, notified or approved (BF18).
 */
export async function acknowledge(_previous: AcknowledgeState, form: FormData): Promise<AcknowledgeState> {
  const id = parseId(form.get("id"));
  if (id === null) return { error: "notFound" };
  const locale = hasLocale(routing.locales, form.get("locale")) ? String(form.get("locale")) : routing.defaultLocale;

  const result = await apiPost(`/alerts/${id}/acknowledge`, { note: cleanNote(form.get("note")) });
  if (!result.ok) return { error: acknowledgeError(result.status) };

  const back = registerHref(parseView(form.get("view")), parseLevel(form.get("level")));
  redirect(`/${locale}${back}${back.includes("?") ? "&" : "?"}done=${id}`);
}
