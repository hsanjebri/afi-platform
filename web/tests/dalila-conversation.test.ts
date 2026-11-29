import { describe, expect, it } from "vitest";

import {
  applyReply,
  buildRequest,
  buildResume,
  conversationLanguage,
  CONVERSATION_ID_PATTERN,
  DEVICE_ID_PATTERN,
  DEVICE_STORAGE_KEY,
  deviceId,
  forgotten,
  isReply,
  keptConversation,
  LANGUAGES,
  labelOf,
  newDeviceId,
  rememberConversation,
  TEXT_MAX,
  type ChoiceOption,
  type Reply,
} from "@/lib/dalila-conversation";

function memoryStorage(initial: Record<string, string> = {}) {
  const store = new Map(Object.entries(initial));
  return {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => void store.set(key, value),
    removeItem: (key: string) => void store.delete(key),
  };
}

const REPLY: Reply = {
  conversation_id: "0123456789abcdef0123456789abcdef",
  step: "ranked",
  text: "Voici les lots.",
  language: "fr",
  tags: [{ kind: "ZONE", ref: 1 }],
  choices: [{ key: "lot:1001", labels: { fr: "Lot 1001", ar: "القسط 1001", en: "Lot 1001", de: "Grundstück 1001", tr: "Parsel 1001" }, value: 1001 }],
  ranked: [
    {
      rank: 1,
      lot_id: 1002,
      zone_code: 1,
      zone_name_fr: "Zone du port",
      zone_name_ar: "منطقة 1",
      area: 5000,
      score: "0.40000",
      max_score: "1.0",
    },
  ],
  candidates: 4,
  outcome: "ranked",
  model_written: true,
  grounding_problems: [],
  simulated: false,
};

describe("device identity", () => {
  it("is created once and kept", () => {
    const storage = memoryStorage();
    const first = deviceId(storage);
    expect(DEVICE_ID_PATTERN.test(first)).toBe(true);
    expect(first.length).toBeGreaterThanOrEqual(16);
    expect(deviceId(storage)).toBe(first);
    expect(storage.getItem(DEVICE_STORAGE_KEY)).toBe(first);
  });

  it("replaces a stored value that the API would refuse", () => {
    const storage = memoryStorage({ [DEVICE_STORAGE_KEY]: "short" });
    const created = deviceId(storage);
    expect(created).not.toBe("short");
    expect(DEVICE_ID_PATTERN.test(created)).toBe(true);
  });

  it("draws every character from the allowed alphabet", () => {
    for (const value of [0, 0.25, 0.5, 0.999999]) {
      expect(DEVICE_ID_PATTERN.test(newDeviceId(() => value))).toBe(true);
    }
  });

  it("recognises and forgets a kept conversation", () => {
    const storage = memoryStorage();
    expect(keptConversation(storage)).toBeNull();
    rememberConversation(storage, REPLY.conversation_id);
    expect(keptConversation(storage)).toBe(REPLY.conversation_id);
    rememberConversation(storage, null);
    expect(keptConversation(storage)).toBeNull();
    rememberConversation(storage, "not-hex");
    expect(keptConversation(storage)).toBeNull();
  });
});

describe("buildRequest", () => {
  it("sends exactly one of text and choice", () => {
    expect(buildRequest({ deviceId: "d".repeat(16), conversationId: null, language: "fr", text: "5000" })).toEqual({
      device_id: "d".repeat(16),
      language: "fr",
      channel: "web",
      text: "5000",
    });
    expect(
      buildRequest({ deviceId: "d".repeat(16), conversationId: null, language: "fr", choice: "zone:any" }),
    ).toEqual({
      device_id: "d".repeat(16),
      language: "fr",
      channel: "web",
      choice: "zone:any",
    });
  });

  it("carries the screen locale for fr and ar", () => {
    const fr = buildRequest({ deviceId: "d".repeat(16), conversationId: null, language: "fr", text: "5000" });
    const ar = buildRequest({ deviceId: "d".repeat(16), conversationId: null, language: "ar", text: "5000" });
    expect(fr?.language).toBe("fr");
    expect(ar?.language).toBe("ar");
  });

  it("refuses both, neither, and a text over the limit", () => {
    const deviceId16 = "d".repeat(16);
    expect(
      buildRequest({ deviceId: deviceId16, conversationId: null, language: "fr", text: "5000", choice: "zone:any" }),
    ).toBeNull();
    expect(buildRequest({ deviceId: deviceId16, conversationId: null, language: "fr", text: "   " })).toBeNull();
    expect(buildRequest({ deviceId: deviceId16, conversationId: null, language: "fr" })).toBeNull();
    expect(
      buildRequest({ deviceId: deviceId16, conversationId: null, language: "fr", text: "1".repeat(TEXT_MAX + 1) }),
    ).toBeNull();
  });

  it("trims the text and forwards the conversation id", () => {
    const body = buildRequest({
      deviceId: "d".repeat(16),
      conversationId: REPLY.conversation_id,
      language: "ar",
      text: "  5000 m2  ",
    });
    expect(body).toEqual({
      device_id: "d".repeat(16),
      conversation_id: REPLY.conversation_id,
      language: "ar",
      channel: "web",
      text: "5000 m2",
    });
  });
});

describe("buildResume", () => {
  it("returns the body for the smallest accepted device id", () => {
    expect(buildResume({ deviceId: "d".repeat(16), conversationId: REPLY.conversation_id, language: "ar" })).toEqual({
      device_id: "d".repeat(16),
      conversation_id: REPLY.conversation_id,
      language: "ar",
    });
  });

  it("refuses a 15-character device id (the boundary) and a bad conversation id", () => {
    expect(buildResume({ deviceId: "d".repeat(15), conversationId: REPLY.conversation_id, language: "fr" })).toBeNull();
    expect(buildResume({ deviceId: "d".repeat(16), conversationId: null, language: "fr" })).toBeNull();
    expect(buildResume({ deviceId: "d".repeat(16), conversationId: "not-hex", language: "fr" })).toBeNull();
  });
});

describe("the screen reducer", () => {
  it("keeps the conversation id of the reply", () => {
    const next = applyReply({ conversationId: "a".repeat(32), step: "area", reply: null }, REPLY);
    expect(next.conversationId).toBe(REPLY.conversation_id);
    expect(next.step).toBe("ranked");
    expect(next.reply).toEqual(REPLY);
  });

  it("applyReply_accepts_sector_step", () => {
    const next = applyReply(
      { conversationId: null, step: "zone", reply: null },
      { ...REPLY, step: "sector", outcome: "question" },
    );
    expect(next.step).toBe("sector");
    expect(next.conversationId).toBe(REPLY.conversation_id);
  });

  it("resets on a forgotten conversation", () => {
    const next = forgotten();
    expect(next.conversationId).toBeNull();
    expect(next.reply).toBeNull();
    expect(next.step).toBe("governorate");
  });
});

describe("the reply shape", () => {
  it("accepts a reply and refuses a partial body", () => {
    expect(isReply(REPLY)).toBe(true);
    expect(isReply({ ...REPLY, conversation_id: "nope" })).toBe(false);
    expect(isReply({ ...REPLY, ranked: undefined })).toBe(false);
    expect(isReply(null)).toBe(false);
  });

  it("reads the button label in the visitor's language", () => {
    const [option] = REPLY.choices;
    expect(labelOf(option, "fr")).toBe("Lot 1001");
    expect(labelOf(option, "ar")).toBe("القسط 1001");
    expect(labelOf(option, "en")).toBe("Lot 1001");
    expect(labelOf(option, "de")).toBe("Grundstück 1001");
    expect(labelOf(option, "tr")).toBe("Parsel 1001");
  });

  it("falls back from the language to French, then Arabic, then the first label", () => {
    const partial = (labels: Record<string, string>) => ({ key: "zone:1", labels, value: 1 }) as unknown as ChoiceOption;
    expect(labelOf(partial({ fr: "Zone du port", ar: "منطقة" }), "de")).toBe("Zone du port");
    expect(labelOf(partial({ fr: " ", ar: "منطقة" }), "tr")).toBe("منطقة");
    expect(labelOf(partial({ en: "Port zone" }), "tr")).toBe("Port zone");
    expect(labelOf(partial({ de: " ", fr: "" }), "de")).toBe("");
  });

  it("maps every screen locale to a conversation language, French when unknown", () => {
    for (const locale of ["fr", "ar", "en", "de", "tr"]) expect(conversationLanguage(locale)).toBe(locale);
    for (const locale of ["ja", "", "FR", "en-US", "constructor"]) expect(conversationLanguage(locale)).toBe("fr");
    expect([...LANGUAGES]).toEqual(["fr", "ar", "en", "de", "tr"]);
  });

  it("builds a request in en, de and tr", () => {
    for (const language of ["en", "de", "tr"] as const) {
      expect(buildRequest({ deviceId: "d".repeat(16), conversationId: null, language, text: "5000" })?.language).toBe(
        language,
      );
      expect(buildResume({ deviceId: "d".repeat(16), conversationId: REPLY.conversation_id, language })?.language).toBe(
        language,
      );
    }
  });

  it("names the conversation pattern the API uses", () => {
    expect(CONVERSATION_ID_PATTERN.test(REPLY.conversation_id)).toBe(true);
  });
});
