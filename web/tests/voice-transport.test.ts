import { describe, expect, it } from "vitest";
import { VOICE_MAX_BYTES, voiceRequestProblem } from "@/lib/voice-route";
import {
  VOICE_MAX_SECONDS,
  VOICE_NOTICE_VERSION,
  VOICE_SAMPLE_RATE,
  clipFromChunks,
  concatChunks,
  downsample,
  encodeWav,
} from "@/lib/voice-wav";

describe("voice clip encoding", () => {
  it("joins chunks in order", () => {
    expect([...concatChunks([new Float32Array([1, 2]), new Float32Array([3])])]).toEqual([1, 2, 3]);
  });

  it("downsamples 48 kHz to 16 kHz by averaging each group of three", () => {
    const out = downsample(new Float32Array([0, 0.3, 0.6, 1, 1, 1]), 48000);
    expect(out.length).toBe(2);
    expect(out[0]).toBeCloseTo(0.3);
    expect(out[1]).toBeCloseTo(1);
  });

  it("keeps 16 kHz unchanged and refuses upsampling or bad rates", () => {
    expect([...downsample(new Float32Array([0.5, -0.5]), 16000)]).toEqual([0.5, -0.5]);
    expect(() => downsample(new Float32Array(4), 8000)).toThrow(RangeError);
    expect(() => downsample(new Float32Array(4), 0)).toThrow(RangeError);
  });

  it("handles a non-integer ratio (44.1 kHz)", () => {
    expect(downsample(new Float32Array(44100), 44100).length).toBe(16000);
  });

  it("writes a mono 16-bit 16 kHz RIFF header and clips samples", () => {
    const wav = new DataView(encodeWav(new Float32Array([0, 1, -1, 2, -2])));
    const tag = (o: number) => String.fromCharCode(...[0, 1, 2, 3].map((i) => wav.getUint8(o + i)));
    expect([tag(0), tag(8), tag(12), tag(36)]).toEqual(["RIFF", "WAVE", "fmt ", "data"]);
    expect(wav.getUint16(20, true)).toBe(1);
    expect(wav.getUint16(22, true)).toBe(1);
    expect(wav.getUint32(24, true)).toBe(VOICE_SAMPLE_RATE);
    expect(wav.getUint16(34, true)).toBe(16);
    expect(wav.getUint32(40, true)).toBe(10);
    expect(wav.byteLength).toBe(54);
    expect([1, 2, 3, 4, 5].map((i) => wav.getInt16(42 + i * 2, true))).toEqual([0, 32767, -32768, 32767, -32768]);
  });

  it("returns null for nothing recorded and cuts a long recording to the limit", () => {
    expect(clipFromChunks([], 48000)).toBeNull();
    const long = clipFromChunks([new Float32Array(48000 * (VOICE_MAX_SECONDS + 5))], 48000)!;
    expect(long.byteLength).toBe(44 + VOICE_MAX_SECONDS * VOICE_SAMPLE_RATE * 2);
    expect(long.byteLength).toBeLessThanOrEqual(VOICE_MAX_BYTES);
  });

  it("uses the platform's consent notice version", () => {
    expect(VOICE_NOTICE_VERSION).toBe("v1");
  });
});

function req(headers: Record<string, string>) {
  return new Request("https://console.test/api/voice/transcribe", { method: "POST", headers });
}

const OK = { host: "console.test", origin: "https://console.test", "x-voice-consent": "v1", "content-type": "audio/wav" };

describe("voice route checks", () => {
  it("lets a same-origin WAV with consent through", () => {
    expect(voiceRequestProblem(req(OK))).toBeNull();
    expect(voiceRequestProblem(req({ ...OK, "content-type": "audio/wav; codecs=1" }))).toBeNull();
  });

  it("refuses another origin or a malformed one", () => {
    expect(voiceRequestProblem(req({ ...OK, origin: "https://evil.test" }))).toBe(403);
    expect(voiceRequestProblem(req({ ...OK, origin: "not a url" }))).toBe(403);
  });

  it("asks for consent, a WAV and a bounded size", () => {
    const { "x-voice-consent": _c, ...noConsent } = OK;
    expect(voiceRequestProblem(req(noConsent))).toBe(428);
    expect(voiceRequestProblem(req({ ...OK, "content-type": "audio/webm" }))).toBe(415);
    expect(voiceRequestProblem(req({ ...OK, "content-length": String(VOICE_MAX_BYTES + 1) }))).toBe(413);
    expect(voiceRequestProblem(req({ ...OK, "content-length": String(VOICE_MAX_BYTES) }))).toBeNull();
  });
});

describe("Dalila visitor voice (#34)", async () => {
  const { visitorVoiceProblem } = await import("@/lib/voice-route");
  const { isSpokenReply } = await import("@/lib/dalila-conversation");
  const DEVICE = "device-abcdefghijklmnop";

  it("needs a well-formed device id on top of the console checks", () => {
    expect(visitorVoiceProblem(req({ ...OK, "x-device-id": DEVICE }))).toBeNull();
    expect(visitorVoiceProblem(req(OK))).toBe(422);
    expect(visitorVoiceProblem(req({ ...OK, "x-device-id": "short" }))).toBe(422);
    expect(visitorVoiceProblem(req({ ...OK, "x-device-id": DEVICE, origin: "https://evil.test" }))).toBe(403);
  });

  const reply = {
    conversation_id: "0123456789abcdef0123456789abcdef",
    step: "zone",
    text: "Quelle zone ?",
    tags: [],
    choices: [],
    ranked: [],
    outcome: "question",
    model_written: false,
  };

  it("accepts a spoken reply with or without audio and refuses a broken one", () => {
    expect(isSpokenReply({ reply, matched_choice: null, audio_b64: null, audio_mime: null, spoken: false })).toBe(true);
    expect(isSpokenReply({ reply, matched_choice: "governorate:34", audio_b64: "UklGRg==", audio_mime: "audio/wav", spoken: true })).toBe(true);
    expect(isSpokenReply({ reply, audio_b64: "x", audio_mime: "text/html", spoken: true })).toBe(false);
    expect(isSpokenReply({ reply: { ...reply, text: 3 }, spoken: false, audio_b64: null, audio_mime: null })).toBe(false);
    expect(isSpokenReply(null)).toBe(false);
  });
});
