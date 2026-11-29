"use server";

import { apiPost } from "@/lib/api";
import {
  buildRequest,
  buildResume,
  conversationLanguage,
  isReply,
  isSpokenReply,
  type Lang,
  type Reply,
  type SpokenReply,
} from "@/lib/dalila-conversation";

export type TurnState = {
  /** The reply the API gave, or null before the first turn and after a forget. */
  reply: Reply | null;
  /** A failure the screen tells apart: a refused body or an unreachable API. */
  error: "invalid" | "unavailable" | null;
  /** The text the visitor typed, kept so a refusal does not empty the field. */
  text: string;
};

export const INITIAL_TURN: TurnState = { reply: null, error: null, text: "" };

/**
 * One turn of the guided conversation. The screen sends a button key or a typed surface, never both;
 * the device and the conversation come from the browser, the API builds every figure (BF18).
 */
export async function converse(_previous: TurnState, form: FormData): Promise<TurnState> {
  const text = form.get("text");
  const choice = form.get("choice");
  const conversationId = form.get("conversation_id");
  const body = buildRequest({
    deviceId: String(form.get("device_id") ?? ""),
    conversationId: typeof conversationId === "string" && conversationId !== "" ? conversationId : null,
    language: conversationLanguage(String(form.get("language") ?? "")),
    text: typeof text === "string" ? text : null,
    choice: typeof choice === "string" ? choice : null,
  });
  if (body === null) return { reply: null, error: "invalid", text: typeof text === "string" ? text : "" };
  try {
    const result = await apiPost<unknown>("/dalila/conversation", body);
    if (!result.ok) {
      return { reply: null, error: result.status === 422 ? "invalid" : "unavailable", text: body.text ?? "" };
    }
    if (!isReply(result.data)) return { reply: null, error: "unavailable", text: body.text ?? "" };
    return { reply: result.data, error: null, text: "" };
  } catch {
    return { reply: null, error: "unavailable", text: body.text ?? "" };
  }
}

/**
 * Open a kept conversation again: the screen sends its locale and the ids it remembers, never a text.
 * The API redraws the current step by code and never calls the model.
 */
export async function resume(_previous: TurnState, form: FormData): Promise<TurnState> {
  const conversationId = form.get("conversation_id");
  const body = buildResume({
    deviceId: String(form.get("device_id") ?? ""),
    conversationId: typeof conversationId === "string" ? conversationId : null,
    language: conversationLanguage(String(form.get("language") ?? "")),
  });
  if (body === null) return { ...INITIAL_TURN, error: "invalid" };
  try {
    const result = await apiPost<unknown>("/dalila/conversation/resume", body);
    if (!result.ok) return { reply: null, error: result.status === 422 ? "invalid" : "unavailable", text: "" };
    if (!isReply(result.data)) return { reply: null, error: "unavailable", text: "" };
    return { reply: result.data, error: null, text: "" };
  } catch {
    return { reply: null, error: "unavailable", text: "" };
  }
}

export type SpokenState = { spoken: SpokenReply | null; error: "invalid" | "unavailable" | null };

/**
 * A spoken turn (#34): the words the platform heard, already shown to the visitor, go to the conversation; the
 * API matches them to a button or reads them as typed text, and speaks the reply.
 */
export async function converseSpoken(input: {
  deviceId: string;
  conversationId: string | null;
  language: Lang;
  transcript: string;
}): Promise<SpokenState> {
  const transcript = input.transcript.trim();
  if (!transcript || [...transcript].length > 500) return { spoken: null, error: "invalid" };
  const result = await apiPost<unknown>("/dalila/conversation/spoken", {
    device_id: input.deviceId,
    conversation_id: input.conversationId,
    language: input.language,
    channel: "web",
    transcript,
  });
  if (!result.ok) return { spoken: null, error: result.status === 422 ? "invalid" : "unavailable" };
  return isSpokenReply(result.data) ? { spoken: result.data, error: null } : { spoken: null, error: "unavailable" };
}
