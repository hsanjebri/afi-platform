import { readFileSync } from "node:fs";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GET } from "@/app/api/health/route";

const API = "http://api.internal.example:9";

function stubFetch(impl: (url: string, init?: RequestInit) => Promise<Response>) {
  const mock = vi.fn(impl);
  vi.stubGlobal("fetch", mock);
  return mock;
}

describe("health route", () => {
  beforeEach(() => {
    vi.stubEnv("API_URL", API);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it("200 when /ready answers 200", async () => {
    stubFetch(async () => new Response("{}", { status: 200 }));
    const response = await GET();
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ status: "ok", api: "ready" });
  });

  it("503 when /ready answers 503", async () => {
    stubFetch(async () => new Response("{}", { status: 503 }));
    const response = await GET();
    expect(response.status).toBe(503);
    expect(await response.json()).toEqual({ status: "unavailable", api: "not_ready" });
  });

  it("503 when the API answers 500", async () => {
    stubFetch(async () => new Response("boom", { status: 500 }));
    expect((await GET()).status).toBe(503);
  });

  it("503 when fetch rejects", async () => {
    stubFetch(async () => {
      throw new TypeError("fetch failed");
    });
    expect((await GET()).status).toBe(503);
  });

  it("503 when the API is slower than 2 s", async () => {
    vi.useFakeTimers();
    try {
      stubFetch(
        (_url, init) =>
          new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener("abort", () => reject(init.signal?.reason));
          }),
      );
      const pending = GET();
      await vi.advanceTimersByTimeAsync(2100);
      expect((await pending).status).toBe(503);
    } finally {
      vi.useRealTimers();
    }
  });

  it("calls /ready, not /health", async () => {
    const mock = stubFetch(async () => new Response("{}", { status: 200 }));
    await GET();
    expect(mock).toHaveBeenCalledTimes(1);
    expect(mock.mock.calls[0][0]).toBe(`${API}/ready`);
  });

  it("body never contains API_URL", async () => {
    for (const status of [200, 503]) {
      stubFetch(async () => new Response("{}", { status }));
      expect(await (await GET()).text()).not.toContain("api.internal.example");
    }
    stubFetch(async () => {
      throw new Error(`cannot reach ${API}`);
    });
    expect(await (await GET()).text()).not.toContain("api.internal.example");
  });
});

describe("static files", () => {
  it("widget placeholder is small and has no code or URL", () => {
    const text = readFileSync(new URL("../public/widget.js", import.meta.url), "utf8");
    expect(Buffer.byteLength(text)).toBeLessThan(1024);
    const code = text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "").trim();
    expect(code).toBe("");
    expect(text).not.toMatch(/https?:\/\//);
  });

  it("product pages carry their test ids", () => {
    const rassed = readFileSync(new URL("../app/[locale]/(rassed)/rassed/page.tsx", import.meta.url), "utf8");
    const dalila = readFileSync(new URL("../app/[locale]/(dalila)/dalila/page.tsx", import.meta.url), "utf8");
    expect(rassed).toContain('data-testid="rassed-dashboard"');
    expect(dalila).toContain('data-testid="dalila-page"');
  });
});
