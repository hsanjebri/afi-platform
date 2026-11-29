"use server";

import { apiPost } from "@/lib/api";
import { cleanAskQuestion, parseAskAnswer, type AskAnswer } from "@/lib/rassed-ask";

export type AskDataError = "empty" | "tooLong" | "unavailable" | "forbidden";

/** The question is never kept in the state: nothing about it is stored or echoed back. */
export type AskDataState = { answer: AskAnswer | null; error: AskDataError | null };

/**
 * A person asks the data. The platform parses the question and computes the number from code; this action
 * sends the cleaned text, prints nothing about it, and builds no figure (no model, nothing written).
 */
export async function askData(_previous: AskDataState, form: FormData): Promise<AskDataState> {
  const question = cleanAskQuestion(form.get("question"));
  if (question === "empty" || question === "too_long") return { answer: null, error: question === "empty" ? "empty" : "tooLong" };
  try {
    const result = await apiPost<unknown>("/dashboard/rassed/ask", { question });
    if (!result.ok) return { answer: null, error: result.status === 403 ? "forbidden" : "unavailable" };
    const answer = parseAskAnswer(result.data);
    if (answer === null) return { answer: null, error: "unavailable" };
    return { answer, error: null };
  } catch {
    return { answer: null, error: "unavailable" };
  }
}
