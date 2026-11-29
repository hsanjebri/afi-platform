/**
 * The logic of the assistant chat that is not drawing: a spoken turn, the ranked lots for the map and a new
 * conversation. Pure or taking its collaborators as arguments, so each can be tested without a browser.
 */
import {
  rememberAssistantConversation,
  type AssistantReply,
  type SpokenAssistantReply,
} from "./dalila-assistant";
import type { Lang, RankedLot } from "./dalila-conversation";

export type SpokenFailure = "invalid" | "unavailable" | "rate_limited" | "consent" | "voice";

export interface SpokenTurnInput {
  said: string;
  deviceId: string;
  conversationId: string | null;
  language: Lang;
  /** The visitor's `heard` label, put before the words the platform heard. */
  heard: string;
}

export interface SpokenTurnDeps {
  ask: (input: {
    deviceId: string;
    conversationId: string | null;
    language: Lang;
    transcript: string;
    consent: boolean;
  }) => Promise<{ spoken: SpokenAssistantReply | null; error: string | null }>;
  /** True only after the visitor accepted the voice notice. */
  hasConsent: () => boolean;
  play: (audioB64: string, mime: string | null) => void;
}

export type SpokenTurnOutcome =
  | { ok: true; you: string; reply: AssistantReply }
  /** `restore` goes back into the composer so typing still works. */
  | { ok: false; error: SpokenFailure; restore: string };

/** One spoken turn: the visitor's bubble reads "heard" + the transcript, the reply is the written answer, the audio is played. */
export async function runSpokenTurn(input: SpokenTurnInput, deps: SpokenTurnDeps): Promise<SpokenTurnOutcome> {
  const said = input.said;
  if (said.trim() === "") return { ok: false, error: "voice", restore: said };
  try {
    const result = await deps.ask({
      deviceId: input.deviceId,
      conversationId: input.conversationId,
      language: input.language,
      transcript: said,
      consent: deps.hasConsent(),
    });
    if (result.spoken === null) {
      return { ok: false, error: (result.error as SpokenFailure | null) ?? "voice", restore: said };
    }
    const { reply, audio_b64, audio_mime } = result.spoken;
    if (audio_b64 !== null) deps.play(audio_b64, audio_mime);
    return { ok: true, you: `${input.heard} ${said}`, reply };
  } catch {
    return { ok: false, error: "voice", restore: said };
  }
}

/** The ranked lots to hand to the map after a reply, or null when the reply has none (the host keeps the previous list). */
export function rankedForMap(reply: AssistantReply): RankedLot[] | null {
  return reply.guided?.ranked ?? null;
}

export interface NewConversationInput {
  deviceId: string;
  conversationId: string | null;
  forget: (input: { deviceId: string; conversationId: string }) => Promise<boolean>;
  storage: Pick<Storage, "setItem" | "removeItem">;
}

/** Forget the conversation on the API and in the browser; the chat then shows no turn and no kept id. */
export async function startNewConversation(input: NewConversationInput): Promise<{ turns: []; conversationId: null }> {
  rememberAssistantConversation(input.storage, null);
  if (input.conversationId !== null) {
    try {
      await input.forget({ deviceId: input.deviceId, conversationId: input.conversationId });
    } catch {
      // The API could not be reached: the screen still starts clean.
    }
  }
  return { turns: [], conversationId: null };
}
