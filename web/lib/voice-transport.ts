"use client";

import { VOICE_NOTICE_VERSION, clipFromChunks } from "./voice-wav";

/**
 * Where the platform's voice module plugs in (#61, then hands-free in #91): `start` opens the microphone turn,
 * `stop` ends it and returns the transcript written by the platform (never by a browser recogniser), or null.
 */
export interface VoiceTransport {
  start(): Promise<void>;
  stop(): Promise<string | null>;
  /** True when the last `stop` returned null because the service refused or could not be reached. */
  failed?(): boolean;
  /** The same clip in another recognition language; null when unavailable or nothing was heard. */
  again?(locale: string): Promise<string | null>;
}

/** Where the browser sends a clip: the web server, which forwards it to the platform with the session. */
export const VOICE_ROUTE = "/api/voice/transcribe";
/** The same for a Dalila visitor (#34): no session, the device id in `x-device-id`. */
export const VISITOR_VOICE_ROUTE = "/api/dalila/voice/transcribe";

/**
 * The push-to-talk transport (#61): `start` opens the microphone, `stop` closes it and returns the transcript the
 * platform wrote (Cohere or Azure through the voice module), or null when nothing was heard or the service said no;
 * `failed()` then tells the two apart, so the screen does not say "not recognised" when the service never listened.
 * `again(locale)` sends the same clip once more in another recognition language (French: the ar-TN model writes it
 * in Arabic letters); the clip is dropped at the next `start`.
 * The audio is held in memory for the turn only; no browser recogniser is used.
 */
export function createVoiceTransport(
  fetcher: typeof fetch = fetch,
  { route = VOICE_ROUTE, headers = () => ({}) }: { route?: string; headers?: () => Record<string, string> } = {},
): VoiceTransport {
  let stream: MediaStream | null = null;
  let context: AudioContext | null = null;
  let node: ScriptProcessorNode | null = null;
  let chunks: Float32Array[] = [];
  let failed = false;
  let lastClip: ArrayBuffer | null = null;

  async function send(clip: ArrayBuffer, locale?: string): Promise<string | null> {
    failed = false;
    try {
      const res = await fetcher(route, {
        method: "POST",
        headers: {
          ...headers(),
          "content-type": "audio/wav",
          "x-voice-consent": VOICE_NOTICE_VERSION,
          ...(locale ? { "x-voice-locale": locale } : {}),
        },
        body: clip,
      });
      if (!res.ok) {
        failed = true;
        return null;
      }
      const body = (await res.json()) as { text?: unknown };
      return typeof body.text === "string" && body.text.trim() ? body.text.trim() : null;
    } catch {
      failed = true;
      return null;
    }
  }

  async function release(): Promise<void> {
    node?.disconnect();
    stream?.getTracks().forEach((track) => track.stop());
    if (context && context.state !== "closed") await context.close();
    node = null;
    stream = null;
    context = null;
  }

  return {
    async start() {
      await release();
      chunks = [];
      lastClip = null;
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
      });
      context = new AudioContext();
      const source = context.createMediaStreamSource(stream);
      node = context.createScriptProcessor(4096, 1, 1);
      node.onaudioprocess = (event) => chunks.push(new Float32Array(event.inputBuffer.getChannelData(0)));
      source.connect(node);
      node.connect(context.destination);
    },
    async stop() {
      const rate = context?.sampleRate ?? 0;
      await release();
      const clip = rate ? clipFromChunks(chunks, rate) : null;
      chunks = [];
      failed = false;
      lastClip = clip;
      if (!clip) return null;
      return send(clip);
    },
    async again(locale: string) {
      return lastClip ? send(lastClip, locale) : null;
    },
    failed: () => failed,
  };
}
