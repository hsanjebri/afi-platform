"use server";

import { apiPost } from "@/lib/api";
import {
  checklistRequest,
  isPreparationAnswer,
  prepareError,
  toRequest,
  type Missing,
  type PrepareError,
  type PreparationAnswer,
  type PreparationState,
} from "@/lib/preparation";
import { ITEMS } from "@/lib/preparation";

export type StepResult = { ok: true; answer: PreparationAnswer } | { ok: false; error: PrepareError };
export type ChecklistResult = { ok: true; draftId: number } | { ok: false; error: PrepareError };

/** The first message needs only the person's sentence; the server keeps nothing between turns. */
export async function start(question: string, language: "fr" | "ar"): Promise<StepResult> {
  const text = typeof question === "string" ? question.trim() : "";
  if (text === "" || [...text].length > 2000) return { ok: false, error: "invalid" };
  return send({ question: text, language: language === "ar" ? "ar" : "fr" });
}

/** One turn: the state the API returned, the item answered and the words. The estimate is only forwarded. */
export async function answerItem(state: PreparationState, item: Missing, answer: string): Promise<StepResult> {
  if (!ITEMS.includes(item) || typeof answer !== "string") return { ok: false, error: "invalid" };
  return send(toRequest(state, item, answer));
}

async function send(body: PreparationState): Promise<StepResult> {
  const result = await apiPost<unknown>("/preparation", body);
  if (!result.ok) return { ok: false, error: prepareError(result.status) };
  if (!isPreparationAnswer(result.data)) return { ok: false, error: "unavailable" };
  return { ok: true, answer: result.data };
}

/** Creates the checklist as a « projet à valider »; nothing is launched, sent or published (BF18). */
export async function createChecklist(state: PreparationState): Promise<ChecklistResult> {
  const result = await apiPost<{ id?: unknown }>("/preparation/checklist", checklistRequest(state));
  if (!result.ok) return { ok: false, error: prepareError(result.status) };
  const id = result.data.id;
  return typeof id === "number" ? { ok: true, draftId: id } : { ok: false, error: "unavailable" };
}
