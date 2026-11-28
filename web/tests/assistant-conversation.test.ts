import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import { conversationIdOf, nextConversationId } from "@/lib/assistant";

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => undefined }) }));
vi.mock("@/lib/api", () => ({ apiPost: vi.fn(), apiPostNoContent: vi.fn() }));

const ID = "abcdefghijklmnopqrstuv"; // 22 characters, invented
const OTHER = "ABCDEFGHIJKLMNOPQRSTU_";

const answer = (conversation_id?: unknown) => ({
  outcome: "answered",
  sentences: [],
  citations: [],
  conflicts: [],
  notes: [],
  conversation_id,
});

describe("conversationIdOf", () => {
  it("accepts 22 characters of the id alphabet", () => {
    expect(conversationIdOf(ID)).toBe(ID);
    expect(conversationIdOf("A-_zZ09A-_zZ09A-_zZ09AB")).toBeNull(); // 23
    expect(conversationIdOf("A-_zZ09A-_zZ09A-_zZ09A")).toBe("A-_zZ09A-_zZ09A-_zZ09A");
  });
  it("rejects 21 and 23 characters, a colon, a number and null", () => {
    expect(conversationIdOf(ID.slice(1))).toBeNull();
    expect(conversationIdOf(`${ID}x`)).toBeNull();
    expect(conversationIdOf(`${ID.slice(1)}:`)).toBeNull();
    expect(conversationIdOf(1234567890123456789012)).toBeNull();
    expect(conversationIdOf(null)).toBeNull();
    expect(conversationIdOf(undefined)).toBeNull();
  });
});

describe("nextConversationId", () => {
  it("takes the id the API returned", () => {
    expect(nextConversationId(null, { conversation_id: ID })).toBe(ID);
    expect(nextConversationId(ID, { conversation_id: OTHER })).toBe(OTHER);
  });
  it("drops an id that is missing or malformed", () => {
    expect(nextConversationId(ID, {})).toBeNull();
    expect(nextConversationId(ID, { conversation_id: null })).toBeNull();
    expect(nextConversationId(ID, { conversation_id: "a:b" })).toBeNull();
  });
});

describe("apiPostNoContent", () => {
  beforeEach(() => vi.resetModules());
  afterEach(() => vi.unstubAllGlobals());

  async function load() {
    return await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  }

  it("answers ok on a 204 without reading a body", async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    const { apiPostNoContent } = await load();
    expect(await apiPostNoContent("/x", { a: 1 })).toEqual({ ok: true });
    const call = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(call[1].method).toBe("POST");
    expect(call[1].body).toBe('{"a":1}');
  });
  it("answers the status on a refusal", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 403 })));
    const { apiPostNoContent } = await load();
    expect(await apiPostNoContent("/x", {})).toEqual({ ok: false, status: 403 });
  });
  it("answers status 0 when the API is unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("down"); }));
    const { apiPostNoContent } = await load();
    expect(await apiPostNoContent("/x", {})).toEqual({ ok: false, status: 0 });
  });
});

describe("the ask action", () => {
  beforeEach(() => {
    vi.resetModules();
    vi.clearAllMocks();
  });

  async function load() {
    const api = await import("@/lib/api");
    const actions = await import("@/app/[locale]/(rassed)/rassed/legal/actions");
    return { api: vi.mocked(api), ask: actions.ask };
  }
  const initial = { answer: null, error: null, question: "", conversationId: null };
  const form = (o: Record<string, string>) => {
    const f = new FormData();
    for (const [k, v] of Object.entries(o)) f.set(k, v);
    return f;
  };

  it("resets once and returns the initial state on intent=new with a held id", async () => {
    const { api, ask } = await load();
    api.apiPostNoContent.mockResolvedValue({ ok: false, status: 500 });
    const state = await ask({ ...initial, conversationId: ID }, form({ intent: "new", conversation_id: ID, question: "x" }));
    expect(api.apiPostNoContent).toHaveBeenCalledTimes(1);
    expect(api.apiPostNoContent).toHaveBeenCalledWith("/assistant/conversations/reset", {
      assistant: "legal",
      conversation_id: ID,
    });
    expect(api.apiPost).not.toHaveBeenCalled();
    expect(state).toEqual(initial);
  });
  it("does not call the reset route without a valid id", async () => {
    const { api, ask } = await load();
    const state = await ask(initial, form({ intent: "new", conversation_id: "bad:id" }));
    expect(api.apiPostNoContent).not.toHaveBeenCalled();
    expect(state).toEqual(initial);
  });
  it("posts the held id with the question and keeps the returned one", async () => {
    const { api, ask } = await load();
    api.apiPost.mockResolvedValue({ ok: true, data: answer(OTHER) });
    const state = await ask(initial, form({ question: "Que dit l'article 5 ?", locale: "fr", conversation_id: ID }));
    expect(api.apiPost).toHaveBeenCalledTimes(1);
    const [path, body] = api.apiPost.mock.calls[0] as [string, Record<string, unknown>];
    expect(path).toBe("/assistant/ask");
    expect(body.conversation_id).toBe(ID);
    expect(state.conversationId).toBe(OTHER);
  });
  it("omits conversation_id when none is held", async () => {
    const { api, ask } = await load();
    api.apiPost.mockResolvedValue({ ok: true, data: answer(ID) });
    const state = await ask(initial, form({ question: "Bonjour", locale: "fr" }));
    const body = api.apiPost.mock.calls[0][1] as Record<string, unknown>;
    expect("conversation_id" in body).toBe(false);
    expect(state.conversationId).toBe(ID);
  });
  it("keeps the previous id on an API error", async () => {
    const { api, ask } = await load();
    api.apiPost.mockResolvedValue({ ok: false, status: 503 });
    const state = await ask(initial, form({ question: "Bonjour", locale: "fr", conversation_id: ID }));
    expect(state.error).toBe("unavailable");
    expect(state.conversationId).toBe(ID);
  });
});

describe("messages", () => {
  it.each([
    ["fr", fr],
    ["ar", ar],
  ])("%s holds both conversation keys", (_name, messages) => {
    const c = (messages as { assistant: { conversation?: Record<string, unknown> } }).assistant.conversation;
    expect(typeof c?.new).toBe("string");
    expect(typeof c?.active).toBe("string");
    expect(c?.new).not.toBe("");
    expect(c?.active).not.toBe("");
  });
  it("uses the wording fixed by the plan", () => {
    expect(fr.assistant.conversation.new).toBe("Nouvelle conversation");
    expect(ar.assistant.conversation.new).toBe("محادثة جديدة");
  });
});
