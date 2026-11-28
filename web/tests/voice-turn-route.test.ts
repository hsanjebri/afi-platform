import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (name: string) => (name === "afi_web_session" ? { value: "tok123" } : undefined) }),
}));

import { POST } from "@/app/api/voice/turn/route";
import { MAX_TURN_BYTES } from "@/lib/voice-turn";

type Recorded = { url: string; init: RequestInit };
let requests: Recorded[];
let respond: () => Response | Promise<Response>;

const HEARD = { outcome: "heard", text: "les alertes", language: "fr", notice: null, notice_text: null };
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

function turn(bytes: number, headers: Record<string, string> = {}) {
  return new Request("http://web.example/api/voice/turn", {
    method: "POST",
    body: new Uint8Array(bytes),
    headers: { "content-type": "audio/wav", "x-voice-notice": "v1", ...headers },
  });
}

beforeEach(() => {
  requests = [];
  respond = () => json(HEARD);
  vi.stubEnv("API_URL", "http://api.internal.example:9");
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      requests.push({ url, init });
      return respond();
    }),
  );
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("POST /api/voice/turn", () => {
  it("forwards a body at the limit with the session, the content type and the notice version", async () => {
    expect(MAX_TURN_BYTES).toBe(960044);
    const response = await POST(turn(960044));
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual(HEARD);
    expect(requests).toHaveLength(1);
    const { url, init } = requests[0];
    expect(url).toBe("http://api.internal.example:9/voice/turns");
    expect(init.method).toBe("POST");
    expect((init.body as ArrayBuffer).byteLength).toBe(960044);
    expect(init.headers).toMatchObject({ cookie: "afi_session=tok123", "content-type": "audio/wav", "x-voice-notice": "v1" });
  });

  it("refuses one byte over the limit with 413 and never calls the API", async () => {
    const response = await POST(turn(960045));
    expect(response.status).toBe(413);
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(requests).toHaveLength(0);
  });

  it("forwards the notice version the browser sent, and none when it sent none", async () => {
    await POST(turn(100, { "x-voice-notice": "v0" }));
    expect((requests[0].init.headers as Record<string, string>)["x-voice-notice"]).toBe("v0");
    const bare = new Request("http://web.example/api/voice/turn", {
      method: "POST",
      body: new Uint8Array(100),
      headers: { "content-type": "audio/wav" },
    });
    await POST(bare);
    expect((requests[1].init.headers as Record<string, string>)["x-voice-notice"]).toBe("");
  });

  it.each([401, 403, 413, 415])("passes the platform status %i through", async (status) => {
    respond = () => new Response(JSON.stringify({ detail: "x" }), { status });
    const response = await POST(turn(100));
    expect(response.status).toBe(status);
    expect(response.headers.get("cache-control")).toBe("no-store");
  });

  it("answers 502 when the platform cannot be reached", async () => {
    respond = () => Promise.reject(new TypeError("down"));
    const response = await POST(turn(100));
    expect(response.status).toBe(502);
    expect(response.headers.get("cache-control")).toBe("no-store");
  });

  it("is never cached, a refusal outcome included", async () => {
    respond = () => json({ outcome: "voice_not_allowed", text: null, notice: "voice_not_allowed", notice_text: "x" });
    const response = await POST(turn(100));
    expect(response.status).toBe(200);
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect((await response.json()).outcome).toBe("voice_not_allowed");
  });
});
