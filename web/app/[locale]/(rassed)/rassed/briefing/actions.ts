"use server";

import { apiPost } from "@/lib/api";
import {
  briefingError,
  cleanQuestion,
  isBriefingReply,
  isDraftSummary,
  isSuggestionTopic,
  replyView,
  synthesisError,
  type BriefingError,
  type DraftSummary,
  type ReplyView,
  type SynthesisError,
} from "@/lib/briefing";

export type AskState = {
  view: ReplyView | null;
  error: BriefingError | null;
  question: string;
};

export type SynthesisState = {
  draft: DraftSummary | null;
  error: SynthesisError | null;
};

const UNAVAILABLE: ReplyView = { kind: "unavailable", text: "" };

/**
 * A person asks the DG briefing, by a suggested topic or by free text. The platform answers from code;
 * this action never creates a draft and writes nothing (BF18).
 */
export async function ask(_previous: AskState, form: FormData): Promise<AskState> {
  const rawQuestion = form.get("question");
  const question = typeof rawQuestion === "string" ? rawQuestion : "";
  const language = form.get("locale") === "ar" ? "ar" : "fr";

  const topic = form.get("topic");
  let body: { topic: string; language: string } | { question: string; language: string };
  if (topic !== null) {
    if (!isSuggestionTopic(topic)) return { view: null, error: "invalid", question };
    body = { topic, language };
  } else {
    const cleaned = cleanQuestion(rawQuestion);
    if (cleaned === "empty" || cleaned === "too_long") return { view: null, error: "invalid", question };
    body = { question: cleaned, language };
  }

  try {
    const result = await apiPost<unknown>("/assistant/briefing", body);
    if (!result.ok) {
      const error = briefingError(result.status);
      if (error === "unavailable") return { view: UNAVAILABLE, error: null, question };
      return { view: null, error, question };
    }
    if (!isBriefingReply(result.data)) return { view: UNAVAILABLE, error: null, question };
    return { view: replyView(result.data), error: null, question };
  } catch {
    return { view: UNAVAILABLE, error: null, question };
  }
}

/**
 * A person asks Rassed to prepare the DG synthesis draft. The body is empty: every figure is read by the
 * platform. The draft stays a « projet à valider » until a person validates it.
 */
export async function prepareSynthesis(_previous: SynthesisState, _form: FormData): Promise<SynthesisState> {
  try {
    const result = await apiPost<unknown>("/drafts/dg-syntheses", {});
    if (!result.ok) return { draft: null, error: synthesisError(result.status) };
    if (!isDraftSummary(result.data)) return { draft: null, error: "unavailable" };
    return { draft: result.data, error: null };
  } catch {
    return { draft: null, error: "unavailable" };
  }
}
