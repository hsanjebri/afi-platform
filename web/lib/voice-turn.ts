/**
 * What the screen and its proxy agree on for one push-to-talk turn (#61). Pure constants and parsing, safe for the
 * browser and the server. The platform owns the real values: tests/voice-turn.test.ts keeps these two in step with it.
 */
import { TARGET_RATE, maxSamples } from "./pcm";

/** Longest recording, in seconds (the platform's VOICE_MAX_UTTERANCE_S default). */
export const MAX_TURN_SECONDS = 30;

/** The largest WAV body a turn may carry: a 44-byte header plus MAX_TURN_SECONDS of 16 kHz mono 16-bit audio. */
export const MAX_TURN_BYTES = 44 + 2 * maxSamples(MAX_TURN_SECONDS, TARGET_RATE);

/** The version of the consent text the Director General accepted, sent with every turn (the platform's `consent_notice_version`). */
export const VOICE_NOTICE_VERSION = "v1";

/** The transcript of a platform answer, only when it was heard; every refusal (and any odd shape) is null. */
export function heardText(body: unknown): string | null {
  if (typeof body !== "object" || body === null) return null;
  const { outcome, text } = body as { outcome?: unknown; text?: unknown };
  if (outcome !== "heard" || typeof text !== "string" || text.trim() === "") return null;
  return text;
}
