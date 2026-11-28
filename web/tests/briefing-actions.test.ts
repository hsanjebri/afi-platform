import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (name: string) => (name === "afi_web_session" ? { value: "tok123" } : undefined) }),
}));

import { ask, prepareSynthesis, type AskState, type SynthesisState } from "@/app/[locale]/(rassed)/rassed/briefing/actions";
import { SUGGESTIONS } from "@/lib/briefing";

type Recorded = { url: string; method: string | undefined; body: unknown };
let requests: Recorded[];
let respond: () => Response | Promise<Response>;

const REPLY = { text: "Deux lots.", outcome: "code_answer", language: "fr", route: "at_risk", model_written: false };
const DRAFT = { id: 7, kind: "dg_synthesis", title: "Synthèse", label: "projet à valider", status: "pending" };
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

const INITIAL_ASK: AskState = { view: null, error: null, question: "" };
const INITIAL_SYNTHESIS: SynthesisState = { draft: null, error: null };

function form(entries: Record<string, string>): FormData {
  const f = new FormData();
  for (const [k, v] of Object.entries(entries)) f.set(k, v);
  return f;
}

beforeEach(() => {
  requests = [];
  respond = () => json(REPLY);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      requests.push({ url, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      return respond();
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const truncated = () => new Response('{"text": "Deux', { status: 200 });
const unreadable = () => {
  const res = new Response("x", { status: 200 });
  vi.spyOn(res, "json").mockRejectedValue(new Error("body read failed"));
  return res;
};

describe("ask", () => {
  it("a suggestion sends topic", async () => {
    const state = await ask(INITIAL_ASK, form({ topic: "at_risk", locale: "fr" }));
    expect(requests).toHaveLength(1);
    expect(requests[0].url).toMatch(/\/assistant\/briefing$/);
    expect(requests[0].body).toEqual({ topic: "at_risk", language: "fr" });
    expect(requests[0].body).not.toHaveProperty("question");
    expect(state.view?.kind).toBe("answer");
  });

  it("free text sends question", async () => {
    await ask(INITIAL_ASK, form({ question: "  Où en est-on ?  ", locale: "fr" }));
    expect(requests[0].body).toEqual({ question: "Où en est-on ?", language: "fr" });
    expect(requests[0].body).not.toHaveProperty("topic");
  });

  it("the locale reaches the request", async () => {
    await ask(INITIAL_ASK, form({ topic: "alerts", locale: "ar" }));
    await ask(INITIAL_ASK, form({ question: "q", locale: "ar" }));
    await ask(INITIAL_ASK, form({ question: "q", locale: "xx" }));
    expect(requests.map((r) => (r.body as { language: string }).language)).toEqual(["ar", "ar", "fr"]);
  });

  it("an unknown topic is refused without a request", async () => {
    const state = await ask(INITIAL_ASK, form({ topic: "drop_tables", locale: "fr" }));
    expect(requests).toHaveLength(0);
    expect(state.error).toBe("invalid");
    expect(state.view).toBeNull();
  });

  it("an empty or too long question is refused without a request", async () => {
    expect((await ask(INITIAL_ASK, form({ question: "   " }))).error).toBe("invalid");
    expect((await ask(INITIAL_ASK, form({ question: "a".repeat(4001) }))).error).toBe("invalid");
    expect(requests).toHaveLength(0);
  });

  it("ask never creates a draft", async () => {
    for (const s of SUGGESTIONS) await ask(INITIAL_ASK, form({ topic: s.topic, locale: "fr" }));
    await ask(INITIAL_ASK, form({ question: "Prépare la synthèse DG", locale: "fr" }));
    expect(requests).toHaveLength(SUGGESTIONS.length + 1);
    for (const r of requests) {
      expect(r.url).not.toContain("/drafts");
      expect(r.url).toMatch(/\/assistant\/briefing$/);
    }
  });

  it("malformed 2xx body shows unavailable", async () => {
    for (const bad of [truncated, unreadable]) {
      respond = bad;
      const state = await ask(INITIAL_ASK, form({ topic: "at_risk" }));
      expect(state.view).toEqual({ kind: "unavailable", text: "" });
      expect(state.error).toBeNull();
    }
  });

  it("a well-formed 2xx with an unknown outcome shows unavailable", async () => {
    respond = () => json({ text: "x", outcome: "weird", model_written: true });
    expect((await ask(INITIAL_ASK, form({ topic: "at_risk" }))).view).toEqual({ kind: "unavailable", text: "" });
    respond = () => json({ text: "x", outcome: "answered", model_written: "yes" });
    expect((await ask(INITIAL_ASK, form({ topic: "at_risk" }))).view).toEqual({ kind: "unavailable", text: "" });
  });

  it("a body of the wrong shape, a 5xx and an unreachable API show unavailable", async () => {
    respond = () => json({ hello: "world" });
    expect((await ask(INITIAL_ASK, form({ topic: "at_risk" }))).view?.kind).toBe("unavailable");
    respond = () => json({}, 503);
    expect((await ask(INITIAL_ASK, form({ topic: "at_risk" }))).view?.kind).toBe("unavailable");
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new Error("down"))));
    expect((await ask(INITIAL_ASK, form({ topic: "at_risk" }))).view?.kind).toBe("unavailable");
  });

  it("maps refusals to messages", async () => {
    respond = () => json({}, 403);
    expect((await ask(INITIAL_ASK, form({ topic: "at_risk" }))).error).toBe("forbidden");
    respond = () => json({}, 422);
    expect((await ask(INITIAL_ASK, form({ topic: "at_risk" }))).error).toBe("invalid");
  });
});

describe("prepareSynthesis", () => {
  it("prepareSynthesis posts an empty body to /drafts/dg-syntheses", async () => {
    respond = () => json(DRAFT, 201);
    const state = await prepareSynthesis(INITIAL_SYNTHESIS, form({ question: "ignored", topic: "x" }));
    expect(requests).toHaveLength(1);
    expect(requests[0].url).toMatch(/\/drafts\/dg-syntheses$/);
    expect(requests[0].method).toBe("POST");
    expect(requests[0].body).toEqual({});
    expect(state).toEqual({ draft: DRAFT, error: null });
  });

  it("malformed 2xx body shows unavailable", async () => {
    for (const bad of [truncated, unreadable, () => json({ id: "x" }, 201)]) {
      respond = bad;
      expect(await prepareSynthesis(INITIAL_SYNTHESIS, form({}))).toEqual({ draft: null, error: "unavailable" });
    }
  });

  it("409 maps to noData", async () => {
    respond = () => json({ detail: "x" }, 409);
    expect((await prepareSynthesis(INITIAL_SYNTHESIS, form({}))).error).toBe("noData");
  });

  it("403 maps to forbidden and 500 to unavailable", async () => {
    respond = () => json({}, 403);
    expect((await prepareSynthesis(INITIAL_SYNTHESIS, form({}))).error).toBe("forbidden");
    respond = () => json({}, 500);
    expect((await prepareSynthesis(INITIAL_SYNTHESIS, form({}))).error).toBe("unavailable");
  });
});
