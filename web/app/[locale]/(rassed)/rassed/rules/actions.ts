"use server";

import { revalidatePath } from "next/cache";
import { hasLocale } from "next-intl";
import { routing } from "@/i18n/routing";
import { apiPost } from "@/lib/api";
import { decisionError, decisionRequest, type DecisionError, type InternalAction } from "@/lib/internal-rules";

export type DecideState = { error: DecisionError | null; done: boolean };

const ACTIONS: readonly InternalAction[] = ["validate", "deactivate", "undo"];

/**
 * A person validates, deactivates or undoes a decision on an internal rule. The API takes the person and the role
 * from the session; the form only carries the reason and, to validate, the fingerprint shown to the person (BF18).
 */
export async function decide(_previous: DecideState, form: FormData): Promise<DecideState> {
  const rule = form.get("rule");
  const action = form.get("action");
  const reason = form.get("reason");
  const fingerprint = form.get("fingerprint");
  const locale = form.get("locale");
  if (
    typeof rule !== "string" ||
    !/^[a-z0-9_]{1,64}$/.test(rule) ||
    typeof action !== "string" ||
    !(ACTIONS as readonly string[]).includes(action) ||
    typeof reason !== "string"
  ) {
    return { error: "invalid", done: false };
  }
  const request = decisionRequest(action as InternalAction, reason, typeof fingerprint === "string" ? fingerprint : undefined);
  if (request === null) return { error: "invalid", done: false };
  const result = await apiPost(`/rules/internal/${rule}/${request.path}`, request.body);
  if (!result.ok) return { error: decisionError(result.status), done: false };
  if (typeof locale === "string" && hasLocale(routing.locales, locale)) revalidatePath(`/${locale}/rassed/rules`, "page");
  return { error: null, done: true };
}
