"use server";

import { apiPost } from "@/lib/api";
import {
  briefingError,
  cleanQuestion,
  isBriefingReply,
  isDraftSummary,
  isSuggestionTopic,
  replyView,
  SUGGESTIONS,
  synthesisError,
  type BriefingError,
  type DraftSummary,
  type ReplyView,
  type SuggestionKey,
  type SynthesisError,
} from "@/lib/briefing";

export type AskState = {
  view: ReplyView | null;
  error: BriefingError | null;
  question: string;
  /** What this answer replies to, shown above it so a new answer is never mistaken for the previous one. */
  asked?: { kind: "topic"; key: SuggestionKey } | { kind: "text"; text: string } | null;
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
  let asked: AskState["asked"];
  if (topic !== null) {
    if (!isSuggestionTopic(topic)) return { view: null, error: "invalid", question, asked: null };
    body = { topic, language };
    const key = SUGGESTIONS.find((s) => s.topic === topic)?.key;
    asked = key ? { kind: "topic", key } : null;
  } else {
    const cleaned = cleanQuestion(rawQuestion);
    if (cleaned === "empty" || cleaned === "too_long") return { view: null, error: "invalid", question, asked: null };
    body = { question: cleaned, language };
    asked = { kind: "text", text: cleaned };
  }

  try {
    const result = await apiPost<unknown>("/assistant/briefing", body);
    if (!result.ok) {
      const error = briefingError(result.status);
      if (error === "unavailable") return { view: UNAVAILABLE, error: null, question, asked };
      return { view: null, error, question, asked };
    }
    if (!isBriefingReply(result.data)) return { view: UNAVAILABLE, error: null, question, asked };
    return { view: replyView(result.data), error: null, question, asked };
  } catch {
    return { view: UNAVAILABLE, error: null, question, asked };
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
