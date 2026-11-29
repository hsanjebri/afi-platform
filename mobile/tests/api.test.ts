import { describe, expect, it } from "vitest";

import {
  allowTranscribe,
  apiBase,
  consentNeeded,
  createClient,
  errorFor,
  TRANSCRIBE_PER_MINUTE,
  voiceHeaders,
} from "../lib/api";
import { buildConverse, buildResume, buildSpoken } from "../lib/dalila";
import { emptyResponse, jsonResponse, scriptedFetch } from "./api_helpers";
import { CONVERSATION_ID, DEVICE_ID, rankedReply } from "./reply_helpers";

const BASE = "http://192.0.2.10:8000";
const wav = new Uint8Array([82, 73, 70, 70, 1, 2, 3]).buffer;
const speech = { text: "je cherche un terrain", language: "fr", audio_ms: 1800 };

describe("apiBase", () => {
  it("is null for a missing, empty or non-http address", () => {
    expect(apiBase(undefined)).toBeNull();
    expect(apiBase("")).toBeNull();
    expect(apiBase("   ")).toBeNull();
    expect(apiBase("ftp://x")).toBeNull();
    expect(apiBase("192.0.2.10:8000")).toBeNull();
  });

  it("drops the trailing slash and accepts http and https", () => {
    expect(apiBase("http://h:8000/")).toBe("http://h:8000");
    expect(apiBase("https://h")).toBe("https://h");
    expect(apiBase(" https://h/api// ")).toBe("https://h/api");
  });
});

describe("errorFor", () => {
  it("names the refusals of the API and leaves the rest as server", () => {
    expect(errorFor(413)).toBe("too_long");
    expect(errorFor(415)).toBe("unsupported_audio");
    expect(errorFor(422)).toBe("invalid");
    expect(errorFor(428)).toBe("consent");
    expect(errorFor(429)).toBe("rate_limit");
    expect(errorFor(503)).toBe("unavailable");
    expect(errorFor(500)).toBe("server");
    expect(errorFor(418)).toBe("server");
  });
});

describe("allowTranscribe", () => {
  const now = 1_000_000;
  const calls = (n: number, at: number) => Array.from({ length: n }, () => at);

  it("mirrors the server's 12 calls per minute", () => {
    expect(TRANSCRIBE_PER_MINUTE).toBe(12);
  });

  it("accepts the 12th call and refuses the 13th within the window", () => {
    expect(allowTranscribe(calls(11, now - 1000), now)).toBe(true);
    expect(allowTranscribe(calls(12, now - 1000), now)).toBe(false);
  });

  it("frees a slot when the oldest call is exactly 60 000 ms old, not 59 999", () => {
    expect(allowTranscribe(calls(12, now - 59_999), now)).toBe(false);
    expect(allowTranscribe([now - 60_000, ...calls(11, now - 1000)], now)).toBe(true);
    expect(allowTranscribe([now - 59_999, ...calls(11, now - 1000)], now)).toBe(false);
  });

  it("a clock that goes back frees nothing", () => {
    expect(allowTranscribe(calls(12, now), now - 30_000)).toBe(false);
  });

  it("accepts the first call", () => {
    expect(allowTranscribe([], now)).toBe(true);
  });
});

describe("consent", () => {
  it("is needed for null, empty and an old version, not for v1", () => {
    expect(consentNeeded(null)).toBe(true);
    expect(consentNeeded("")).toBe(true);
    expect(consentNeeded("v0")).toBe(true);
    expect(consentNeeded("V1")).toBe(true);
    expect(consentNeeded("v1")).toBe(false);
  });

  it("voiceHeaders has exactly the three headers, and none without consent or with a bad device id", () => {
    expect(voiceHeaders(DEVICE_ID, "v1")).toEqual({
      "x-device-id": DEVICE_ID,
      "x-voice-consent": "v1",
      "content-type": "audio/wav",
    });
    expect(voiceHeaders(DEVICE_ID, null)).toBeNull();
    expect(voiceHeaders("short", "v1")).toBeNull();
  });
});

describe("transcribe", () => {
  it("sends the three headers and the clip as the body", async () => {
    const { fetchImpl, calls } = scriptedFetch(jsonResponse(speech));
    const result = await createClient(fetchImpl, BASE).transcribe(wav, DEVICE_ID, "v1");
    expect(result).toEqual({ ok: true, value: speech });
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe(`${BASE}/voice/visitor/transcribe`);
    expect(calls[0].init.method).toBe("POST");
    expect(calls[0].init.headers).toEqual({
      "x-device-id": DEVICE_ID,
      "x-voice-consent": "v1",
      "content-type": "audio/wav",
    });
    expect(calls[0].init.body).toBe(wav);
  });

  it("makes no network call without consent and answers consent", async () => {
    const { fetchImpl, calls } = scriptedFetch();
    const client = createClient(fetchImpl, BASE);
    expect(await client.transcribe(wav, DEVICE_ID, null)).toEqual({ ok: false, error: "consent" });
    expect(await client.transcribe(wav, DEVICE_ID, "v0")).toEqual({ ok: false, error: "consent" });
    expect(calls).toHaveLength(0);
  });

  it("makes no call with a device id the API would refuse", async () => {
    const { fetchImpl, calls } = scriptedFetch();
    expect(await createClient(fetchImpl, BASE).transcribe(wav, "short", "v1")).toEqual({ ok: false, error: "invalid" });
    expect(calls).toHaveLength(0);
  });

  it("maps 429, 428, 413 and 415 to their errors", async () => {
    const { fetchImpl } = scriptedFetch(
      emptyResponse(429),
      emptyResponse(428),
      emptyResponse(413),
      emptyResponse(415),
    );
    const client = createClient(fetchImpl, BASE);
    const errors = [];
    for (let i = 0; i < 4; i++) errors.push((await client.transcribe(wav, DEVICE_ID, "v1")) as { error: string });
    expect(errors.map((e) => e.error)).toEqual(["rate_limit", "consent", "too_long", "unsupported_audio"]);
  });

  it("refuses a body that is not a transcription instead of showing it", async () => {
    const { fetchImpl } = scriptedFetch(jsonResponse({ text: "x", audio_ms: -1 }), jsonResponse("nope"));
    const client = createClient(fetchImpl, BASE);
    expect(await client.transcribe(wav, DEVICE_ID, "v1")).toEqual({ ok: false, error: "server" });
    expect(await client.transcribe(wav, DEVICE_ID, "v1")).toEqual({ ok: false, error: "server" });
  });
});

describe("conversation routes", () => {
  it("converse posts the JSON turn and returns the reply as written", async () => {
    const reply = rankedReply();
    const { fetchImpl, calls } = scriptedFetch(jsonResponse(reply));
    const body = buildConverse({ deviceId: DEVICE_ID, conversationId: null, lang: "fr", text: "bonjour" })!;
    const result = await createClient(fetchImpl, BASE).converse(body);
    expect(result).toEqual({ ok: true, value: reply });
    expect(calls[0].url).toBe(`${BASE}/dalila/conversation`);
    expect(JSON.parse(calls[0].init.body as string)).toEqual(body);
    expect((calls[0].init.headers as Record<string, string>)["content-type"]).toBe("application/json");
    if (result.ok) {
      expect(result.value.ranked[0].score).toBe("0.40000");
      expect(result.value.ranked[0].max_score).toBe("1.0");
    }
  });

  it("resume posts to /resume", async () => {
    const { fetchImpl, calls } = scriptedFetch(jsonResponse(rankedReply()));
    const body = buildResume({ deviceId: DEVICE_ID, conversationId: CONVERSATION_ID, lang: "ar" })!;
    expect((await createClient(fetchImpl, BASE).resume(body)).ok).toBe(true);
    expect(calls[0].url).toBe(`${BASE}/dalila/conversation/resume`);
  });

  it("spoken accepts no audio and keeps spoken=false", async () => {
    const answer = { reply: rankedReply(), matched_choice: null, audio_b64: null, audio_mime: null, spoken: false };
    const { fetchImpl, calls } = scriptedFetch(jsonResponse(answer));
    const body = buildSpoken({ deviceId: DEVICE_ID, conversationId: CONVERSATION_ID, lang: "fr", transcript: "oui" })!;
    const result = await createClient(fetchImpl, BASE).spoken(body);
    expect(result).toEqual({ ok: true, value: answer });
    expect(calls[0].url).toBe(`${BASE}/dalila/conversation/spoken`);
    expect(result.ok && result.value.spoken).toBe(false);
    expect(result.ok && result.value.audio_b64).toBeNull();
  });

  it("a half reply is a server error, never rendered", async () => {
    const { fetchImpl } = scriptedFetch(jsonResponse({ text: "x" }), new Response("<html>", { status: 200 }));
    const client = createClient(fetchImpl, BASE);
    const body = buildConverse({ deviceId: DEVICE_ID, conversationId: null, lang: "fr", text: "bonjour" })!;
    expect(await client.converse(body)).toEqual({ ok: false, error: "server" });
    expect(await client.converse(body)).toEqual({ ok: false, error: "server" });
  });

  it("an exception of the network is `network`, a status 503 is `unavailable`", async () => {
    const { fetchImpl } = scriptedFetch(new TypeError("Network request failed"), emptyResponse(503));
    const client = createClient(fetchImpl, BASE);
    const body = buildConverse({ deviceId: DEVICE_ID, conversationId: null, lang: "fr", text: "bonjour" })!;
    expect(await client.converse(body)).toEqual({ ok: false, error: "network" });
    expect(await client.converse(body)).toEqual({ ok: false, error: "unavailable" });
  });

  it("a request that takes longer than the timeout is aborted and answers `network`", async () => {
    const hanging = ((_url: string, init?: RequestInit) =>
      new Promise((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
      })) as unknown as typeof fetch;
    const body = buildConverse({ deviceId: DEVICE_ID, conversationId: null, lang: "fr", text: "bonjour" })!;
    expect(await createClient(hanging, BASE, 20).converse(body)).toEqual({ ok: false, error: "network" });
  });
});

describe("forgotten", () => {
  it("sends DELETE with the device header and succeeds on 204", async () => {
    const { fetchImpl, calls } = scriptedFetch(emptyResponse(204));
    const result = await createClient(fetchImpl, BASE).forgotten(CONVERSATION_ID, DEVICE_ID);
    expect(result).toEqual({ ok: true, value: null });
    expect(calls[0].url).toBe(`${BASE}/dalila/conversation/${CONVERSATION_ID}`);
    expect(calls[0].init.method).toBe("DELETE");
    expect(calls[0].init.headers).toEqual({ "x-device-id": DEVICE_ID });
  });

  it("makes no call for ids the API would refuse", async () => {
    const { fetchImpl, calls } = scriptedFetch();
    const client = createClient(fetchImpl, BASE);
    expect(await client.forgotten("abc", DEVICE_ID)).toEqual({ ok: false, error: "invalid" });
    expect(await client.forgotten(CONVERSATION_ID, "short")).toEqual({ ok: false, error: "invalid" });
    expect(calls).toHaveLength(0);
  });

  it("reports a refused delete", async () => {
    const { fetchImpl } = scriptedFetch(emptyResponse(422));
    expect(await createClient(fetchImpl, BASE).forgotten(CONVERSATION_ID, DEVICE_ID)).toEqual({
      ok: false,
      error: "invalid",
    });
  });
});
