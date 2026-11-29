import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (name: string) => (name === "afi_web_session" ? { value: "tok123" } : undefined) }),
}));

import { askData, type AskDataState } from "@/app/[locale]/(rassed)/rassed/ask-data-actions";

type Recorded = { url: string; body: unknown };
let requests: Recorded[];
let respond: () => Response | Promise<Response>;

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const METRIC = {
  id: "late_tenders",
  name_fr: "Retards",
  name_ar: "متأخرة",
  definition_fr: "def",
  definition_ar: "تعريف",
  unit_fr: "AO",
  unit_ar: "ع",
  filters: ["governorate"],
  risk: false,
};
const ANSWER = {
  status: "answered",
  as_of: "2026-11-29",
  metric: METRIC,
  filters: {},
  value: 4,
  lots: 4,
  forecast: null,
  label: null,
  unknown_terms: [],
  candidates: [],
  available_metrics: [],
  governorates: [],
};
const INITIAL: AskDataState = { answer: null, error: null };
const form = (question: string) => {
  const f = new FormData();
  f.set("question", question);
  return f;
};

beforeEach(() => {
  requests = [];
  respond = () => json(ANSWER);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      requests.push({ url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      return respond();
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("askData", () => {
  it("posts the trimmed question and returns the parsed answer, keeping no question", async () => {
    const state = await askData(INITIAL, form("  combien ?  "));
    expect(requests).toHaveLength(1);
    expect(requests[0].url).toMatch(/\/dashboard\/rassed\/ask$/);
    expect(requests[0].body).toEqual({ question: "combien ?" });
    expect(state.error).toBeNull();
    expect(state.answer?.value).toBe(4);
    expect(JSON.stringify(state)).not.toContain("combien");
  });

  it("an empty or too long question is refused without a request", async () => {
    expect((await askData(INITIAL, form("   "))).error).toBe("empty");
    expect((await askData(INITIAL, form("a".repeat(501)))).error).toBe("tooLong");
    expect((await askData(INITIAL, form("a".repeat(500)))).error).toBeNull();
    expect(requests).toHaveLength(1);
  });

  it("maps 403 to forbidden, 5xx to unavailable", async () => {
    respond = () => json({}, 403);
    expect((await askData(INITIAL, form("q"))).error).toBe("forbidden");
    respond = () => json({}, 500);
    expect((await askData(INITIAL, form("q"))).error).toBe("unavailable");
  });

  it("an unreachable API and a malformed payload are unavailable", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new Error("down"))));
    expect(await askData(INITIAL, form("q"))).toEqual({ answer: null, error: "unavailable" });
    vi.unstubAllGlobals();
    vi.stubGlobal("fetch", vi.fn(async () => json({ hello: "world" })));
    expect(await askData(INITIAL, form("q"))).toEqual({ answer: null, error: "unavailable" });
    vi.stubGlobal("fetch", vi.fn(async () => json({ ...ANSWER, status: "out_of_scope" })));
    expect((await askData(INITIAL, form("q"))).error).toBe("unavailable");
  });
});
