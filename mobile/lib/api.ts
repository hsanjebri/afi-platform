/**
 * The phone's HTTP client for the public Dalila routes and the visitor transcription (#37).
 * It sends turns and clips and returns what the API answered: a body that is not of the expected shape is an
 * error (`server`), never rendered half-way. No error body is read, nothing is logged, no audio is kept.
 */
import {
  CONVERSATION_ID_PATTERN,
  DEVICE_ID_PATTERN,
  isPushToTalkReply,
  isReply,
  isSpokenReply,
  type ConverseBody,
  type PushToTalkReply,
  type Reply,
  type ResumeBody,
  type SpokenBody,
  type SpokenReply,
} from "./dalila";

export type ApiError =
  | "network"
  | "invalid"
  | "consent"
  | "rate_limit"
  | "too_long"
  | "unsupported_audio"
  | "unavailable"
  | "server";

export type Result<T> = { ok: true; value: T } | { ok: false; error: ApiError };

/** The consent notice version the voice screen shows; equals VOICE_CONSENT_NOTICE_VERSION on the platform. */
export const VOICE_NOTICE_VERSION = "v1";
/** `VISITOR_CALLS_PER_MINUTE` of platform/modules/voice/adapters/http.py: transcriptions per device and minute. */
export const TRANSCRIBE_PER_MINUTE = 12;
export const TRANSCRIBE_WINDOW_MS = 60_000;
export const REQUEST_TIMEOUT_MS = 30_000;

/** The API address from `EXPO_PUBLIC_API_URL`: http(s) only, no trailing slash; `null` when missing or not a URL. */
export function apiBase(raw: string | undefined): string | null {
  const value = (raw ?? "").trim();
  if (!/^https?:\/\/[^\s/?#]+/i.test(value)) return null;
  if (/\s/.test(value)) return null;
  return value.replace(/\/+$/, "");
}

/** What a refused status means for the screen; the body of the error is never read. */
export function errorFor(status: number): ApiError {
  switch (status) {
    case 413:
      return "too_long";
    case 415:
      return "unsupported_audio";
    case 422:
      return "invalid";
    case 428:
      return "consent";
    case 429:
      return "rate_limit";
    case 503:
      return "unavailable";
    default:
      return "server";
  }
}

/**
 * Whether one more transcription may be sent now, under the server's own window: `limit` calls in the last
 * `windowMs`. A call made exactly `windowMs` ago has expired; a clock that goes back frees nothing.
 */
export function allowTranscribe(
  sentAt: readonly number[],
  now: number,
  limit = TRANSCRIBE_PER_MINUTE,
  windowMs = TRANSCRIBE_WINDOW_MS,
): boolean {
  const inWindow = sentAt.filter((t) => now - t < windowMs).length;
  return inWindow < limit;
}

/** True unless the visitor accepted exactly the notice version the platform expects. */
export function consentNeeded(acceptedVersion: string | null): boolean {
  return acceptedVersion !== VOICE_NOTICE_VERSION;
}

export type VoiceHeaders = { "x-device-id": string; "x-voice-consent": string; "content-type": "audio/wav" };

/** The three headers of a transcription; `null` without consent or with a device id the API would refuse. */
export function voiceHeaders(deviceId: string, acceptedVersion: string | null): VoiceHeaders | null {
  if (consentNeeded(acceptedVersion) || acceptedVersion === null) return null;
  if (!DEVICE_ID_PATTERN.test(deviceId)) return null;
  return { "x-device-id": deviceId, "x-voice-consent": acceptedVersion, "content-type": "audio/wav" };
}

export interface DalilaClient {
  converse(body: ConverseBody): Promise<Result<Reply>>;
  resume(body: ResumeBody): Promise<Result<Reply>>;
  spoken(body: SpokenBody): Promise<Result<SpokenReply>>;
  transcribe(wav: ArrayBuffer, deviceId: string, acceptedVersion: string | null): Promise<Result<PushToTalkReply>>;
  forgotten(conversationId: string, deviceId: string): Promise<Result<null>>;
}

export function createClient(fetchImpl: typeof fetch, base: string, timeoutMs = REQUEST_TIMEOUT_MS): DalilaClient {
  async function send(path: string, init: RequestInit): Promise<Result<Response>> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await fetchImpl(`${base}${path}`, { ...init, signal: controller.signal });
      if (!response.ok) return { ok: false, error: errorFor(response.status) };
      return { ok: true, value: response };
    } catch {
      return { ok: false, error: "network" };
    } finally {
      clearTimeout(timer);
    }
  }

  async function json<T>(result: Result<Response>, guard: (value: unknown) => value is T): Promise<Result<T>> {
    if (!result.ok) return result;
    let body: unknown;
    try {
      body = await result.value.json();
    } catch {
      return { ok: false, error: "server" };
    }
    return guard(body) ? { ok: true, value: body } : { ok: false, error: "server" };
  }

  const postJson = (path: string, body: unknown) =>
    send(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });

  return {
    converse: async (body) => json(await postJson("/dalila/conversation", body), isReply),
    resume: async (body) => json(await postJson("/dalila/conversation/resume", body), isReply),
    spoken: async (body) => json(await postJson("/dalila/conversation/spoken", body), isSpokenReply),

    async transcribe(wav, deviceId, acceptedVersion) {
      // no consent, no call: the microphone's audio never leaves the phone before the notice was accepted
      if (consentNeeded(acceptedVersion)) return { ok: false, error: "consent" };
      const headers = voiceHeaders(deviceId, acceptedVersion);
      if (headers === null) return { ok: false, error: "invalid" };
      return json(await send("/voice/visitor/transcribe", { method: "POST", headers, body: wav }), isPushToTalkReply);
    },

    async forgotten(conversationId, deviceId) {
      if (!CONVERSATION_ID_PATTERN.test(conversationId) || !DEVICE_ID_PATTERN.test(deviceId)) {
        return { ok: false, error: "invalid" };
      }
      const sent = await send(`/dalila/conversation/${conversationId}`, {
        method: "DELETE",
        headers: { "x-device-id": deviceId },
      });
      return sent.ok ? { ok: true, value: null } : sent;
    },
  };
}
