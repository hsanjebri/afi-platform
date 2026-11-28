"use server";

import { hasLocale } from "next-intl";
import { routing } from "@/i18n/routing";
import { apiPost } from "@/lib/api";
import { askError, cleanQuestion, isAnswer, parsePositiveInt, type AskError, type AssistantAnswer } from "@/lib/assistant";

export type AskState = {
  answer: AssistantAnswer | null;
  error: AskError | "tooLong" | null;
  question: string;
};

/**
 * A person asks the legal assistant. The API answers with code-written sentences and notes from a
 * closed catalogue; nothing is written anywhere and nothing is decided (BF18).
 */
export async function ask(_previous: AskState, form: FormData): Promise<AskState> {
  const raw = form.get("question");
  const question = typeof raw === "string" ? raw : "";
  const cleaned = cleanQuestion(raw);
  if (cleaned === "empty") return { answer: null, error: "invalid", question };
  if (cleaned === "too_long") return { answer: null, error: "tooLong", question };
  const locale = hasLocale(routing.locales, form.get("locale")) ? String(form.get("locale")) : routing.defaultLocale;

  const result = await apiPost<unknown>("/assistant/ask", {
    question: cleaned,
    language: locale,
    tender: parsePositiveInt(form.get("tender")),
    lot: parsePositiveInt(form.get("lot")),
  });
  if (!result.ok) return { answer: null, error: askError(result.status), question };
  if (!isAnswer(result.data)) return { answer: null, error: "unavailable", question };
  return { answer: result.data, error: null, question };
}
