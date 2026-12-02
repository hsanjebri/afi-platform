"use server";

import { hasLocale } from "next-intl";
import { routing } from "@/i18n/routing";
import { apiPost, apiPostNoContent } from "@/lib/api";
import {
  askError,
  cleanQuestion,
  conversationIdOf,
  isAnswer,
  nextConversationId,
  parsePositiveInt,
  type AskError,
  type AssistantAnswer,
} from "@/lib/assistant";

export type AskState = {
  answer: AssistantAnswer | null;
  error: AskError | "tooLong" | null;
  question: string;
  conversationId: string | null;
};

const INITIAL: AskState = { answer: null, error: null, question: "", conversationId: null };

/** `AskRequest.language` accepts fr, ar and en only; every other locale is asked in French. */
function legalLanguage(locale: string): "fr" | "ar" | "en" {
  return locale === "ar" || locale === "en" ? locale : "fr";
}

/**
 * A person asks the legal assistant. The API answers with code-written sentences and notes from a
 * closed catalogue; nothing is written anywhere and nothing is decided (BF18).
 */
export async function ask(_previous: AskState, form: FormData): Promise<AskState> {
  const held = conversationIdOf(form.get("conversation_id"));
  if (form.get("intent") === "new") {
    // The result is not needed: the screen starts afresh whether or not the API could forget.
    if (held) await apiPostNoContent("/assistant/conversations/reset", { assistant: "legal", conversation_id: held });
    return INITIAL;
  }
  const raw = form.get("question");
  const question = typeof raw === "string" ? raw : "";
  const cleaned = cleanQuestion(raw);
  if (cleaned === "empty") return { answer: null, error: "invalid", question, conversationId: held };
  if (cleaned === "too_long") return { answer: null, error: "tooLong", question, conversationId: held };
  const locale = hasLocale(routing.locales, form.get("locale")) ? String(form.get("locale")) : routing.defaultLocale;

  const result = await apiPost<unknown>("/assistant/ask", {
    question: cleaned,
    language: legalLanguage(locale),
    tender: parsePositiveInt(form.get("tender")),
    lot: parsePositiveInt(form.get("lot")),
    ...(held ? { conversation_id: held } : {}),
  });
  if (!result.ok) return { answer: null, error: askError(result.status), question, conversationId: held };
  if (!isAnswer(result.data)) return { answer: null, error: "unavailable", question, conversationId: held };
  return { answer: result.data, error: null, question: cleaned, conversationId: nextConversationId(held, result.data) };
}
