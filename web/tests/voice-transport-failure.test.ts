import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createVoiceTransport } from "@/lib/voice-transport";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

/** A fake microphone: one second of quiet sound at 16 kHz, so `stop` has a clip to send. */
function fakeMicrophone() {
  let processor: { onaudioprocess: ((e: unknown) => void) | null } | null = null;
  class FakeAudioContext {
    sampleRate = 16000;
    state = "running";
    createMediaStreamSource() {
      return { connect: () => undefined };
    }
    createScriptProcessor() {
      processor = { onaudioprocess: null, connect: () => undefined, disconnect: () => undefined } as never;
      return processor;
    }
    get destination() {
      return {};
    }
    async close() {
      this.state = "closed";
    }
  }
  vi.stubGlobal("AudioContext", FakeAudioContext);
  vi.stubGlobal("navigator", {
    mediaDevices: { getUserMedia: async () => ({ getTracks: () => [{ stop: () => undefined }] }) },
  });
  return {
    speak() {
      processor!.onaudioprocess!({ inputBuffer: { getChannelData: () => new Float32Array(16000).fill(0.1) } });
    },
  };
}

async function turn(fetcher: typeof fetch) {
  const mic = fakeMicrophone();
  const transport = createVoiceTransport(fetcher);
  await transport.start();
  mic.speak();
  const said = await transport.stop();
  return { said, failed: transport.failed!() };
}

const reply = (status: number, body: unknown) =>
  (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch;

describe("push-to-talk transport tells a refused service from an empty transcript", () => {
  beforeEach(() => vi.unstubAllGlobals());
  afterEach(() => vi.unstubAllGlobals());

  it("returns the words and no failure when the platform heard a command", async () => {
    expect(await turn(reply(200, { text: " ouvre les alertes " }))).toEqual({ said: "ouvre les alertes", failed: false });
  });

  it("returns null without failure when the platform heard nothing", async () => {
    expect(await turn(reply(200, { text: "  " }))).toEqual({ said: null, failed: false });
  });

  it("marks a failure when the platform refuses the clip (503: voice not cleared for this data level)", async () => {
    expect(await turn(reply(503, { detail: "Service de reconnaissance vocale indisponible." }))).toEqual({
      said: null,
      failed: true,
    });
  });

  it("marks a failure when the server cannot be reached", async () => {
    const down = (async () => {
      throw new TypeError("network");
    }) as unknown as typeof fetch;
    expect(await turn(down)).toEqual({ said: null, failed: true });
  });

  it("clears the failure on the next successful turn", async () => {
    let status = 503;
    const fetcher = (async () => new Response(JSON.stringify({ text: "ouvre les alertes" }), { status })) as unknown as typeof fetch;
    const mic = fakeMicrophone();
    const transport = createVoiceTransport(fetcher);
    await transport.start();
    mic.speak();
    await transport.stop();
    expect(transport.failed!()).toBe(true);
    status = 200;
    await transport.start();
    mic.speak();
    expect(await transport.stop()).toBe("ouvre les alertes");
    expect(transport.failed!()).toBe(false);
  });
});

describe("voice dock messages", () => {
  it("has a distinct 'service unavailable' message in French and Arabic", () => {
    expect(fr.voice.unavailable).toMatch(/indisponible/);
    expect(ar.voice.unavailable).toMatch(/غير متاحة/);
    expect(fr.voice.unavailable).not.toBe(fr.voice.noMatch);
    expect(ar.voice.unavailable).not.toBe(ar.voice.noMatch);
  });
});

describe("second pass in French for the same clip", () => {
  beforeEach(() => vi.unstubAllGlobals());
  afterEach(() => vi.unstubAllGlobals());

  it("re-sends the same clip with the French recognition header", async () => {
    const calls: { locale: string | null; size: number }[] = [];
    const fetcher = (async (_url: string, init: RequestInit) => {
      const h = init.headers as Record<string, string>;
      calls.push({ locale: h["x-voice-locale"] ?? null, size: (init.body as ArrayBuffer).byteLength });
      const text = h["x-voice-locale"] === "fr-FR" ? "lis-moi les alertes" : "لاكارت";
      return new Response(JSON.stringify({ text }), { status: 200 });
    }) as unknown as typeof fetch;
    const mic = fakeMicrophone();
    const transport = createVoiceTransport(fetcher);
    await transport.start();
    mic.speak();
    expect(await transport.stop()).toBe("لاكارت");
    expect(await transport.again!("fr-FR")).toBe("lis-moi les alertes");
    expect(calls.map((c) => c.locale)).toEqual([null, "fr-FR"]);
    expect(calls[0].size).toBe(calls[1].size);
  });

  it("has nothing to re-send before a clip, or after the next start", async () => {
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ text: "x" }), { status: 200 })) as unknown as typeof fetch;
    const mic = fakeMicrophone();
    const transport = createVoiceTransport(fetcher);
    expect(await transport.again!("fr-FR")).toBeNull();
    await transport.start();
    mic.speak();
    await transport.stop();
    await transport.start();
    expect(await transport.again!("fr-FR")).toBeNull();
  });

  it("reports a refused second pass as a failure", async () => {
    let status = 200;
    const fetcher = (async () => new Response(JSON.stringify({ text: "لاكارت" }), { status })) as unknown as typeof fetch;
    const mic = fakeMicrophone();
    const transport = createVoiceTransport(fetcher);
    await transport.start();
    mic.speak();
    await transport.stop();
    status = 422;
    expect(await transport.again!("fr-FR")).toBeNull();
    expect(transport.failed!()).toBe(true);
  });
});
