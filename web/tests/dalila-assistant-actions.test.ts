import { beforeEach, describe, expect, it, vi } from "vitest";

const apiPost = vi.fn();
const apiDelete = vi.fn();
vi.mock("@/lib/api", () => ({
  apiPost: (...args: unknown[]) => apiPost(...args),
  apiDelete: (...args: unknown[]) => apiDelete(...args),
}));

import { INITIAL_ASSISTANT_TURN } from "@/lib/dalila-assistant";
import {
  askAssistant,
  askAssistantSpoken,
  forgetAssistant,
} from "@/app/[locale]/(dalila)/dalila/assistant-actions";

const CID = "0123456789abcdef0123456789abcdef";
const DEVICE = "abcdefghijklmnopqrstuvwx";

const REPLY = {
  conversation_id: CID,
  route: "knowledge",
  outcome: "code_answer",
  text: "Voici.",
  language: "fr",
  script: "latin",
  model_written: false,
  grounding_problems: [],
  blocks: [{ type: "paragraph", text: "Voici." }],
  citations: [],
  guided: null,
  choices: [],
  focus: { zone_code: null, lot_ids: [] },
  study: null,
  simulated: false,
};

function form(fields: Record<string, string>): FormData {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
}

beforeEach(() => {
  apiPost.mockReset();
  apiDelete.mockReset();
});

describe("askAssistant", () => {
  it("posts the request body to the assistant route and returns the reply", async () => {
    apiPost.mockResolvedValue({ ok: true, data: REPLY });
    const state = await askAssistant(
      INITIAL_ASSISTANT_TURN,
      form({ text: "  quels documents ?  ", device_id: DEVICE, conversation_id: CID, language: "ar" }),
    );
    expect(apiPost).toHaveBeenCalledWith("/dalila/assistant", {
      device_id: DEVICE,
      conversation_id: CID,
      text: "quels documents ?",
      choice: null,
      language: "ar",
      channel: "web",
    });
    expect(state).toEqual({ reply: REPLY, error: null, text: "" });
  });

  it("gives invalid, without calling the API, for no text and no choice or for both", async () => {
    expect((await askAssistant(INITIAL_ASSISTANT_TURN, form({ device_id: DEVICE }))).error).toBe("invalid");
    const both = await askAssistant(INITIAL_ASSISTANT_TURN, form({ device_id: DEVICE, text: "x", choice: "flow:restart" }));
    expect(both).toEqual({ reply: null, error: "invalid", text: "x" });
    expect(apiPost).not.toHaveBeenCalled();
  });

  it("maps 422 to invalid, 429 to rate_limited, other statuses and a bad body to unavailable, keeping the text", async () => {
    const send = () => askAssistant(INITIAL_ASSISTANT_TURN, form({ text: "salut", device_id: DEVICE }));
    apiPost.mockResolvedValueOnce({ ok: false, status: 422 });
    expect(await send()).toEqual({ reply: null, error: "invalid", text: "salut" });
    apiPost.mockResolvedValueOnce({ ok: false, status: 429 });
    expect(await send()).toEqual({ reply: null, error: "rate_limited", text: "salut" });
    apiPost.mockResolvedValueOnce({ ok: false, status: 0 });
    expect((await send()).error).toBe("unavailable");
    apiPost.mockResolvedValueOnce({ ok: true, data: { ...REPLY, outcome: undefined } });
    expect((await send()).error).toBe("unavailable");
    apiPost.mockRejectedValueOnce(new Error("boom"));
    expect((await send()).error).toBe("unavailable");
  });
});

describe("askAssistantSpoken", () => {
  const spokenBody = { reply: REPLY, audio_b64: "AAA", audio_mime: "audio/wav", spoken: true };
  const input = { deviceId: DEVICE, conversationId: CID, language: "fr" as const, transcript: " bonjour ", consent: true };

  it("sends the consent header only when consent is true", async () => {
    apiPost.mockResolvedValue({ ok: true, data: spokenBody });
    const withConsent = await askAssistantSpoken(input);
    expect(withConsent).toEqual({ spoken: spokenBody, error: null });
    expect(apiPost).toHaveBeenLastCalledWith(
      "/dalila/assistant/spoken",
      { device_id: DEVICE, conversation_id: CID, transcript: "bonjour", language: "fr", channel: "web" },
      { "X-Voice-Consent": "v1" },
    );
    await askAssistantSpoken({ ...input, consent: false });
    expect(apiPost.mock.calls[1][2]).toBeUndefined();
  });

  it("maps 428 to consent, 429 to rate_limited, 422 to invalid, others to unavailable", async () => {
    for (const [status, error] of [
      [428, "consent"],
      [429, "rate_limited"],
      [422, "invalid"],
      [500, "unavailable"],
    ] as const) {
      apiPost.mockResolvedValueOnce({ ok: false, status });
      expect(await askAssistantSpoken(input)).toEqual({ spoken: null, error });
    }
  });

  it("refuses an empty or over-long transcript without calling the API", async () => {
    expect((await askAssistantSpoken({ ...input, transcript: "  " })).error).toBe("invalid");
    expect((await askAssistantSpoken({ ...input, transcript: "a".repeat(501) })).error).toBe("invalid");
    expect(apiPost).not.toHaveBeenCalled();
  });
});

describe("forgetAssistant", () => {
  it("deletes the conversation with the device header", async () => {
    apiDelete.mockResolvedValue({ ok: true });
    expect(await forgetAssistant({ deviceId: DEVICE, conversationId: CID })).toBe(true);
    expect(apiDelete).toHaveBeenCalledWith(`/dalila/assistant/${CID}`, { "X-Device-Id": DEVICE });
  });

  it("does not call the API for a malformed id, and is false when the API refuses", async () => {
    expect(await forgetAssistant({ deviceId: DEVICE, conversationId: "../x" })).toBe(false);
    expect(apiDelete).not.toHaveBeenCalled();
    apiDelete.mockResolvedValue({ ok: false, status: 500 });
    expect(await forgetAssistant({ deviceId: DEVICE, conversationId: CID })).toBe(false);
  });
});
