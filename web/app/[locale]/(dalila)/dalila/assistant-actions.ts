"use server";

import { apiDelete, apiPost } from "@/lib/api";
import {
  buildAskRequest,
  isAssistantReply,
  isSpokenAssistantReply,
  type AssistantReply,
  type SpokenAssistantReply,
} from "@/lib/dalila-assistant";
import { CONVERSATION_ID_PATTERN, DEVICE_ID_PATTERN, TEXT_MAX, conversationLanguage, type Lang } from "@/lib/dalila-conversation";
import { VOICE_NOTICE_VERSION } from "@/lib/voice-wav";

export type AssistantTurnState = {
  /** The reply the API gave, or null before the first turn and after a failure. */
  reply: AssistantReply | null;
  /** A failure the screen tells apart: a refused body, an unreachable API, or more than 20 turns a minute. */
  error: "invalid" | "unavailable" | "rate_limited" | null;
  /** The text the visitor typed, kept so a refusal does not empty the field. */
  text: string;
};

export const INITIAL_ASSISTANT_TURN: AssistantTurnState = { reply: null, error: null, text: "" };

function failure(status: number): "invalid" | "unavailable" | "rate_limited" {
  if (status === 422) return "invalid";
  if (status === 429) return "rate_limited";
  return "unavailable";
}

/**
 * One free-text or button turn. The device and the conversation come from the browser; the API routes the
 * question, builds every figure and checks every word (BF18).
 */
export async function askAssistant(_previous: AssistantTurnState, form: FormData): Promise<AssistantTurnState> {
  const text = form.get("text");
  const choice = form.get("choice");
  const conversationId = form.get("conversation_id");
  const typed = typeof text === "string" ? text : "";
  const body = buildAskRequest({
    deviceId: String(form.get("device_id") ?? ""),
    conversationId: typeof conversationId === "string" && conversationId !== "" ? conversationId : null,
    language: conversationLanguage(String(form.get("language") ?? "")),
    text: typeof text === "string" ? text : null,
    choice: typeof choice === "string" ? choice : null,
  });
  if (body === null) return { reply: null, error: "invalid", text: typed };
  try {
    const result = await apiPost<unknown>("/dalila/assistant", body);
    if (!result.ok) return { reply: null, error: failure(result.status), text: typed };
    if (!isAssistantReply(result.data)) return { reply: null, error: "unavailable", text: typed };
    return { reply: result.data, error: null, text: "" };
  } catch {
    return { reply: null, error: "unavailable", text: typed };
  }
}

export type AssistantSpokenState = {
  spoken: SpokenAssistantReply | null;
  error: "invalid" | "unavailable" | "rate_limited" | "consent" | null;
};

/**
 * A spoken turn: the words the platform heard, already shown to the visitor, go to the assistant, which answers
 * and speaks the same checked text. The consent header is sent only when the visitor accepted the notice.
 */
export async function askAssistantSpoken(input: {
  deviceId: string;
  conversationId: string | null;
  language: Lang;
  transcript: string;
  consent: boolean;
}): Promise<AssistantSpokenState> {
  const transcript = input.transcript.trim();
  if (!transcript || [...transcript].length > TEXT_MAX) return { spoken: null, error: "invalid" };
  try {
    const result = await apiPost<unknown>(
      "/dalila/assistant/spoken",
      {
        device_id: input.deviceId,
        conversation_id: input.conversationId,
        transcript,
        language: input.language,
        channel: "web",
      },
      input.consent ? { "X-Voice-Consent": VOICE_NOTICE_VERSION } : undefined,
    );
    if (!result.ok) return { spoken: null, error: result.status === 428 ? "consent" : failure(result.status) };
    return isSpokenAssistantReply(result.data)
      ? { spoken: result.data, error: null }
      : { spoken: null, error: "unavailable" };
  } catch {
    return { spoken: null, error: "unavailable" };
  }
}

/** The visitor forgets the conversation: the API drops the assistant state and the guided state it points to. */
export async function forgetAssistant(input: { deviceId: string; conversationId: string }): Promise<boolean> {
  if (!DEVICE_ID_PATTERN.test(input.deviceId) || !CONVERSATION_ID_PATTERN.test(input.conversationId)) return false;
  try {
    const result = await apiDelete(`/dalila/assistant/${input.conversationId}`, { "X-Device-Id": input.deviceId });
    return result.ok;
  } catch {
    return false;
  }
}
