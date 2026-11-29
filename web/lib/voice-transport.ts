"use client";

import { VOICE_NOTICE_VERSION, clipFromChunks } from "./voice-wav";

/**
 * Where the platform's voice module plugs in (#61, then hands-free in #91): `start` opens the microphone turn,
 * `stop` ends it and returns the transcript written by the platform (never by a browser recogniser), or null.
 */
export interface VoiceTransport {
  start(): Promise<void>;
  stop(): Promise<string | null>;
}

/** Where the browser sends a clip: the web server, which forwards it to the platform with the session. */
export const VOICE_ROUTE = "/api/voice/transcribe";
/** The same for a Dalila visitor (#34): no session, the device id in `x-device-id`. */
export const VISITOR_VOICE_ROUTE = "/api/dalila/voice/transcribe";

/**
 * The push-to-talk transport (#61): `start` opens the microphone, `stop` closes it and returns the transcript the
 * platform wrote (Cohere or Azure through the voice module), or null when nothing was heard or the service said no.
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
      if (!clip) return null;
      try {
        const res = await fetcher(route, {
          method: "POST",
          headers: { ...headers(), "content-type": "audio/wav", "x-voice-consent": VOICE_NOTICE_VERSION },
          body: clip,
        });
        if (!res.ok) return null;
        const body = (await res.json()) as { text?: unknown };
        return typeof body.text === "string" && body.text.trim() ? body.text.trim() : null;
      } catch {
        return null;
      }
    },
  };
}
