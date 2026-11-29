import { describe, expect, it, vi } from "vitest";
import { ASSISTANT_STORAGE_KEY, type AssistantReply, type SpokenAssistantReply } from "@/lib/dalila-assistant";
import { rankedForMap, runSpokenTurn, startNewConversation } from "@/lib/dalila-assistant-turn";
import type { Reply } from "@/lib/dalila-conversation";

const CID = "0123456789abcdef0123456789abcdef";
const DEVICE = "d".repeat(32);

function reply(over: Partial<AssistantReply> = {}): AssistantReply {
  return {
    conversation_id: CID,
    route: "knowledge",
    outcome: "code_answer",
    text: "Réponse écrite.",
    language: "fr",
    script: "latin",
    model_written: false,
    grounding_problems: [],
    blocks: [],
    citations: [],
    guided: null,
    choices: [],
    focus: { zone_code: null, lot_ids: [] },
    study: null,
    simulated: false,
    ...over,
  };
}

const spoken = (over: Partial<SpokenAssistantReply> = {}): SpokenAssistantReply => ({
  reply: reply(),
  audio_b64: "QUJD",
  audio_mime: "audio/wav",
  spoken: true,
  ...over,
});

const INPUT = { said: "un terrain à Sfax", deviceId: DEVICE, conversationId: null, language: "fr" as const, heard: "Entendu :" };

describe("runSpokenTurn", () => {
  it("shows the heard words as the visitor message, the written answer as the reply, and plays the audio", async () => {
    const play = vi.fn();
    const out = await runSpokenTurn(INPUT, {
      ask: async () => ({ spoken: spoken(), error: null }),
      hasConsent: () => true,
      play,
    });
    expect(out).toEqual({ ok: true, you: "Entendu : un terrain à Sfax", reply: reply() });
    expect(play).toHaveBeenCalledWith("QUJD", "audio/wav");
  });

  it("plays nothing when the answer has no audio", async () => {
    const play = vi.fn();
    await runSpokenTurn(INPUT, {
      ask: async () => ({ spoken: spoken({ audio_b64: null, audio_mime: null, spoken: false }), error: null }),
      hasConsent: () => true,
      play,
    });
    expect(play).not.toHaveBeenCalled();
  });

  it("sends the consent flag only when consent was given", async () => {
    const ask = vi.fn(async (_input: { consent: boolean }) => ({ spoken: spoken(), error: null }));
    await runSpokenTurn(INPUT, { ask, hasConsent: () => false, play: vi.fn() });
    await runSpokenTurn(INPUT, { ask, hasConsent: () => true, play: vi.fn() });
    expect(ask.mock.calls.map((c) => c[0].consent)).toEqual([false, true]);
  });

  it.each([
    ["an error", { spoken: null, error: "unavailable" }, "unavailable"],
    ["refused consent", { spoken: null, error: "consent" }, "consent"],
  ])("on %s the transcript goes back to the composer and nothing is played", async (_n, result, error) => {
    const play = vi.fn();
    const out = await runSpokenTurn(INPUT, { ask: async () => result, hasConsent: () => false, play });
    expect(out).toEqual({ ok: false, error, restore: INPUT.said });
    expect(play).not.toHaveBeenCalled();
  });

  it("a thrown call is a voice error and keeps the transcript", async () => {
    const out = await runSpokenTurn(INPUT, {
      ask: async () => {
        throw new Error("network");
      },
      hasConsent: () => true,
      play: vi.fn(),
    });
    expect(out).toEqual({ ok: false, error: "voice", restore: INPUT.said });
  });

  it("an empty transcript asks nothing and is a voice error", async () => {
    const ask = vi.fn();
    const out = await runSpokenTurn({ ...INPUT, said: "  " }, { ask, hasConsent: () => true, play: vi.fn() });
    expect(ask).not.toHaveBeenCalled();
    expect(out).toEqual({ ok: false, error: "voice", restore: "  " });
  });
});

describe("rankedForMap", () => {
  const ranked = [{ rank: 1, lot_id: 5 }] as unknown as Reply["ranked"];
  it("hands over the ranked lots when the reply has them", () => {
    expect(rankedForMap(reply({ guided: { ranked } as unknown as Reply }))).toBe(ranked);
  });
  it("hands over nothing when the reply has no guided part", () => {
    expect(rankedForMap(reply())).toBeNull();
  });
});

describe("startNewConversation", () => {
  const storage = () => ({ setItem: vi.fn(), removeItem: vi.fn() });

  it("forgets the conversation on the API and in the browser and empties the chat", async () => {
    const forget = vi.fn(async () => true);
    const s = storage();
    const out = await startNewConversation({ deviceId: DEVICE, conversationId: CID, forget, storage: s });
    expect(forget).toHaveBeenCalledWith({ deviceId: DEVICE, conversationId: CID });
    expect(s.removeItem).toHaveBeenCalledWith(ASSISTANT_STORAGE_KEY);
    expect(out).toEqual({ turns: [], conversationId: null });
  });

  it("with no conversation yet it calls no API but still clears", async () => {
    const forget = vi.fn();
    const out = await startNewConversation({ deviceId: DEVICE, conversationId: null, forget, storage: storage() });
    expect(forget).not.toHaveBeenCalled();
    expect(out).toEqual({ turns: [], conversationId: null });
  });

  it("still clears when the API call throws", async () => {
    const forget = vi.fn(async () => {
      throw new Error("down");
    });
    const out = await startNewConversation({ deviceId: DEVICE, conversationId: CID, forget, storage: storage() });
    expect(out).toEqual({ turns: [], conversationId: null });
  });
});
