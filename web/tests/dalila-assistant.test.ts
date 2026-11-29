import { describe, expect, it } from "vitest";

import {
  ASSISTANT_STORAGE_KEY,
  buildAskRequest,
  isAssistantReply,
  isSpokenAssistantReply,
  keptAssistantConversation,
  rankedTable,
  rememberAssistantConversation,
  studyHref,
  type AssistantReply,
} from "@/lib/dalila-assistant";
import type { Reply } from "@/lib/dalila-conversation";

const CID = "0123456789abcdef0123456789abcdef";

const GUIDED: Reply = {
  conversation_id: CID,
  step: "ranked",
  text: "Voici les lots.",
  language: "fr",
  tags: [],
  choices: [],
  ranked: [
    { rank: 1, lot_id: 1002, zone_code: 1, zone_name_fr: "Zone du port", zone_name_ar: "منطقة 1", area: 5000, score: "0.40000", max_score: "1.0" },
  ],
  candidates: 4,
  outcome: "ranked",
  model_written: false,
  grounding_problems: [],
  simulated: false,
};

function reply(over: Record<string, unknown> = {}): AssistantReply {
  return {
    conversation_id: CID,
    route: "knowledge",
    outcome: "code_answer",
    text: "Voici.",
    language: "fr",
    script: "latin",
    model_written: false,
    grounding_problems: [],
    blocks: [{ type: "paragraph", text: "Voici." }, { type: "table", columns: ["a"], rows: [["1"]] }],
    citations: [
      { kind: "source_page", title: "AFI", url: "https://afi.tn/x", document: null, page: null, article: null, version: null, excerpt: "texte", fetched_at: null, label: "internal" },
    ],
    guided: null,
    choices: [],
    focus: { zone_code: null, lot_ids: [] },
    study: null,
    simulated: false,
    ...over,
  } as AssistantReply;
}

function memoryStorage(initial: Record<string, string> = {}) {
  const store = new Map(Object.entries(initial));
  return {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => void store.set(key, value),
    removeItem: (key: string) => void store.delete(key),
  };
}

describe("isAssistantReply", () => {
  it("accepts a whole reply", () => {
    expect(isAssistantReply(reply())).toBe(true);
    expect(isAssistantReply(reply({ guided: GUIDED, study: { lot_id: 1002, lang: "fr" } }))).toBe(true);
  });

  it("refuses a missing outcome", () => {
    const { outcome: _outcome, ...rest } = reply();
    expect(isAssistantReply(rest)).toBe(false);
    expect(isAssistantReply(reply({ outcome: "made_up" }))).toBe(false);
  });

  it("refuses a block of unknown type", () => {
    expect(isAssistantReply(reply({ blocks: [{ type: "html", text: "<b>x</b>" }] }))).toBe(false);
  });

  it("refuses a citation with a javascript: url, and keeps a null url", () => {
    const base = reply().citations[0];
    expect(isAssistantReply(reply({ citations: [{ ...base, url: "javascript:alert(1)" }] }))).toBe(false);
    expect(isAssistantReply(reply({ citations: [{ ...base, url: "data:text/html,x" }] }))).toBe(false);
    expect(isAssistantReply(reply({ citations: [{ ...base, url: null }] }))).toBe(true);
  });

  it("refuses a bad conversation id, a bad study language and a non-object", () => {
    expect(isAssistantReply(reply({ conversation_id: "nope" }))).toBe(false);
    expect(isAssistantReply(reply({ study: { lot_id: 1, lang: "de" } }))).toBe(false);
    expect(isAssistantReply(null)).toBe(false);
  });
});

describe("isSpokenAssistantReply", () => {
  it("needs a whole reply and the spoken flag", () => {
    expect(isSpokenAssistantReply({ reply: reply(), audio_b64: null, audio_mime: null, spoken: false })).toBe(true);
    expect(isSpokenAssistantReply({ reply: reply(), audio_b64: "AAA", audio_mime: "audio/wav", spoken: true })).toBe(true);
    expect(isSpokenAssistantReply({ reply: { text: "x" }, audio_b64: null, audio_mime: null, spoken: false })).toBe(false);
    expect(isSpokenAssistantReply({ reply: reply(), audio_b64: null, audio_mime: null })).toBe(false);
  });
});

describe("buildAskRequest", () => {
  const base = { deviceId: "abcdefghijklmnop", conversationId: null, language: "fr" as const };

  it("takes exactly one of text and choice", () => {
    expect(buildAskRequest({ ...base, text: "bonjour", choice: "flow:restart" })).toBeNull();
    expect(buildAskRequest({ ...base })).toBeNull();
    expect(buildAskRequest({ ...base, text: "   ", choice: "" })).toBeNull();
    expect(buildAskRequest({ ...base, text: "  bonjour  " })).toEqual({
      device_id: "abcdefghijklmnop",
      conversation_id: null,
      text: "bonjour",
      choice: null,
      language: "fr",
      channel: "web",
    });
    expect(buildAskRequest({ ...base, choice: "lot:1001" })?.choice).toBe("lot:1001");
  });

  it("accepts 500 characters and refuses 501", () => {
    expect(buildAskRequest({ ...base, text: "a".repeat(500) })).not.toBeNull();
    expect(buildAskRequest({ ...base, text: "a".repeat(501) })).toBeNull();
    expect(buildAskRequest({ ...base, text: `  ${"a".repeat(500)}  ` })).not.toBeNull();
  });
});

describe("kept conversation", () => {
  it("round-trips a valid id and drops a malformed one", () => {
    const storage = memoryStorage();
    rememberAssistantConversation(storage, CID);
    expect(storage.getItem(ASSISTANT_STORAGE_KEY)).toBe(CID);
    expect(keptAssistantConversation(storage)).toBe(CID);
    rememberAssistantConversation(storage, null);
    expect(keptAssistantConversation(storage)).toBeNull();
    expect(keptAssistantConversation(memoryStorage({ [ASSISTANT_STORAGE_KEY]: "bad" }))).toBeNull();
  });

  it("never throws when storage refuses", () => {
    const broken = {
      getItem: () => {
        throw new Error("denied");
      },
      setItem: () => {
        throw new Error("quota");
      },
      removeItem: () => {
        throw new Error("denied");
      },
    };
    expect(keptAssistantConversation(broken)).toBeNull();
    expect(() => rememberAssistantConversation(broken, CID)).not.toThrow();
    expect(() => rememberAssistantConversation(broken, null)).not.toThrow();
  });
});

describe("studyHref", () => {
  it("builds the study route and encodes its values", () => {
    expect(studyHref({ lot_id: 1002, lang: "ar" })).toBe("/api/dalila/study?lot_id=1002&lang=ar");
    expect(studyHref({ lot_id: 7, lang: "fr&x=1" as "fr" })).toBe("/api/dalila/study?lot_id=7&lang=fr%26x%3D1");
  });
});

describe("rankedTable", () => {
  const labels = { rank: "Rang", lot: "Lot", zone: "Zone", area: "Surface", score: "Score" };

  it("is null without a guided reply or ranked lots", () => {
    expect(rankedTable(reply(), labels)).toBeNull();
    expect(rankedTable(reply({ guided: { ...GUIDED, ranked: [] } }), labels)).toBeNull();
  });

  it("builds a table block from the ranked lots, zone name in the reply language", () => {
    expect(rankedTable(reply({ guided: GUIDED }), labels)).toEqual({
      type: "table",
      columns: ["Rang", "Lot", "Zone", "Surface", "Score"],
      rows: [["1", "1002", "Zone du port", "5000", "0.40000/1.0"]],
    });
    const arabic = rankedTable(reply({ guided: GUIDED, language: "ar" }), labels);
    expect(arabic?.type === "table" && arabic.rows[0][2]).toBe("منطقة 1");
  });
});
