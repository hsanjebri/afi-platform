import { describe, expect, it } from "vitest";

import {
  applyReply,
  buildConverse,
  buildResume,
  buildSpoken,
  forgotten,
  INITIAL,
  isPushToTalkReply,
  isReply,
  isSpokenReply,
  labelOf,
  newDeviceId,
  TEXT_MAX,
  zoneName,
  DEVICE_ID_PATTERN,
} from "../lib/dalila";
import { CONVERSATION_ID, DEVICE_ID, rankedReply } from "./reply_helpers";

const base = { deviceId: DEVICE_ID, conversationId: null, lang: "fr" as const };

describe("buildConverse", () => {
  it("accepts 500 characters of text and refuses 501", () => {
    expect(buildConverse({ ...base, text: "a".repeat(TEXT_MAX) })?.text).toHaveLength(500);
    expect(buildConverse({ ...base, text: "a".repeat(TEXT_MAX + 1) })).toBeNull();
  });

  it("takes text alone or a choice alone, never both and never neither", () => {
    expect(buildConverse({ ...base, text: "bonjour" })).toEqual({ device_id: DEVICE_ID, language: "fr", text: "bonjour" });
    expect(buildConverse({ ...base, choice: "area:any" })).toEqual({
      device_id: DEVICE_ID,
      language: "fr",
      choice: "area:any",
    });
    expect(buildConverse({ ...base, text: "bonjour", choice: "area:any" })).toBeNull();
    expect(buildConverse({ ...base })).toBeNull();
    expect(buildConverse({ ...base, text: "   " })).toBeNull();
  });

  it("trims the text before counting it", () => {
    expect(buildConverse({ ...base, text: `  ${"a".repeat(500)}  ` })?.text).toHaveLength(500);
  });

  it("leaves conversation_id out when null and sends it when valid", () => {
    expect("conversation_id" in buildConverse({ ...base, text: "x" })!).toBe(false);
    expect(buildConverse({ ...base, conversationId: CONVERSATION_ID, text: "x" })?.conversation_id).toBe(CONVERSATION_ID);
    expect(buildConverse({ ...base, conversationId: "short", text: "x" })).toBeNull();
  });

  it("refuses a choice key the API would refuse and a device id outside the pattern", () => {
    expect(buildConverse({ ...base, choice: "Not A Key" })).toBeNull();
    expect(buildConverse({ ...base, deviceId: "short", text: "x" })).toBeNull();
  });
});

describe("buildResume", () => {
  it("accepts a device id of 16 and 64 characters and refuses 15, 65 and empty", () => {
    const resume = (deviceId: string) => buildResume({ deviceId, conversationId: CONVERSATION_ID, lang: "ar" });
    expect(resume("a".repeat(16))).not.toBeNull();
    expect(resume("a".repeat(64))).not.toBeNull();
    expect(resume("a".repeat(15))).toBeNull();
    expect(resume("a".repeat(65))).toBeNull();
    expect(resume("")).toBeNull();
  });

  it("accepts 32 lowercase hex characters and refuses 31 and uppercase", () => {
    const resume = (conversationId: string | null) => buildResume({ ...base, conversationId });
    expect(resume("a".repeat(32))).toEqual({ device_id: DEVICE_ID, conversation_id: "a".repeat(32), language: "fr" });
    expect(resume("a".repeat(31))).toBeNull();
    expect(resume("A".repeat(32))).toBeNull();
    expect(resume(null)).toBeNull();
  });
});

describe("buildSpoken", () => {
  it("accepts a transcript of 1 character and 500, refuses 0 and 501", () => {
    const spoken = (transcript: string) => buildSpoken({ ...base, transcript });
    expect(spoken("a")?.transcript).toBe("a");
    expect(spoken("a".repeat(500))).not.toBeNull();
    expect(spoken("")).toBeNull();
    expect(spoken("   ")).toBeNull();
    expect(spoken("a".repeat(501))).toBeNull();
  });

  it("knows only the languages fr and ar", () => {
    expect(buildSpoken({ ...base, lang: "ar", transcript: "مرحبا" })?.language).toBe("ar");
    expect(buildSpoken({ ...base, lang: "en" as never, transcript: "hello" })).toBeNull();
  });

  it("names the transcript, not text, and the conversation only when there is one", () => {
    const body = buildSpoken({ ...base, transcript: "je cherche un terrain" })!;
    expect(body).toEqual({ device_id: DEVICE_ID, transcript: "je cherche un terrain", language: "fr" });
    expect(buildSpoken({ ...base, conversationId: CONVERSATION_ID, transcript: "x" })?.conversation_id).toBe(
      CONVERSATION_ID,
    );
  });
});

describe("isReply", () => {
  it("accepts a valid body and keeps the Decimal scores as the API wrote them", () => {
    const reply = rankedReply();
    expect(isReply(reply)).toBe(true);
    expect(reply.ranked[0].score).toBe("0.40000");
    expect(reply.ranked[0].max_score).toBe("1.0");
    expect(isReply(JSON.parse(JSON.stringify(reply)))).toBe(true);
  });

  it("rejects a short conversation id, a missing ranked and a simulated that is not a boolean", () => {
    expect(isReply(rankedReply({ conversation_id: "abc" }))).toBe(false);
    const { ranked: _ranked, ...withoutRanked } = rankedReply();
    expect(isReply(withoutRanked)).toBe(false);
    expect(isReply({ ...rankedReply(), simulated: "true" })).toBe(false);
    expect(isReply({ ...rankedReply(), simulated: undefined })).toBe(false);
  });

  it("accepts_a_reply_at_the_sector_step", () => {
    const reply = rankedReply({
      step: "sector",
      outcome: "question",
      choices: [
        { key: "sector:sector_a", labels: { fr: "Secteur A", ar: "قطاع أ" }, value: null },
        { key: "sector:other", labels: { fr: "Autre", ar: "آخر" }, value: null },
      ],
    });
    expect(isReply(reply)).toBe(true);
  });

  it("still_rejects_an_unknown_step: rejects an unknown step, an unknown outcome, a numeric score and non-objects", () => {
    expect(isReply({ ...rankedReply(), step: "payment" })).toBe(false);
    expect(isReply({ ...rankedReply(), outcome: "awarded" })).toBe(false);
    const numeric = rankedReply();
    (numeric.ranked[0] as unknown as { score: number }).score = 0.4;
    expect(isReply(numeric)).toBe(false);
    expect(isReply(null)).toBe(false);
    expect(isReply("reply")).toBe(false);
  });
});

describe("isSpokenReply", () => {
  it("accepts a reply with no audio and keeps spoken=false", () => {
    const body = { reply: rankedReply(), matched_choice: null, audio_b64: null, audio_mime: null, spoken: false };
    expect(isSpokenReply(body)).toBe(true);
    expect(body.spoken).toBe(false);
  });

  it("accepts a WAV audio and rejects another mime or a missing spoken flag", () => {
    const body = { reply: rankedReply(), matched_choice: "area:any", audio_b64: "AAAA", audio_mime: "audio/wav", spoken: true };
    expect(isSpokenReply(body)).toBe(true);
    expect(isSpokenReply({ ...body, audio_mime: "audio/mp3" })).toBe(false);
    expect(isSpokenReply({ ...body, spoken: undefined })).toBe(false);
    expect(isSpokenReply({ ...body, reply: { text: "x" } })).toBe(false);
  });
});

describe("isPushToTalkReply", () => {
  it("accepts audio_ms of 0 and rejects -1", () => {
    expect(isPushToTalkReply({ text: "bonjour", language: "fr", audio_ms: 0 })).toBe(true);
    expect(isPushToTalkReply({ text: "bonjour", language: "fr", audio_ms: -1 })).toBe(false);
    expect(isPushToTalkReply({ text: "bonjour", language: "fr", audio_ms: 1.5 })).toBe(false);
  });

  it("accepts a null language and the other languages the detector knows, rejects an unknown one", () => {
    expect(isPushToTalkReply({ text: "x", language: null, audio_ms: 10 })).toBe(true);
    expect(isPushToTalkReply({ text: "x", language: "en", audio_ms: 10 })).toBe(true);
    expect(isPushToTalkReply({ text: "x", language: "zz", audio_ms: 10 })).toBe(false);
    expect(isPushToTalkReply({ language: "fr", audio_ms: 10 })).toBe(false);
  });
});

describe("state and labels", () => {
  it("applyReply keeps the conversation id, step and reply; forgotten drops everything", () => {
    const reply = rankedReply();
    const state = applyReply(INITIAL, reply);
    expect(state).toEqual({ conversationId: CONVERSATION_ID, step: "ranked", reply });
    expect(forgotten()).toEqual({ conversationId: null, step: "governorate", reply: null });
  });

  it("labelOf renders the API label of the language as written", () => {
    const option = { key: "area:any", labels: { fr: "Peu importe", ar: "لا يهم" }, value: null };
    expect(labelOf(option, "fr")).toBe("Peu importe");
    expect(labelOf(option, "ar")).toBe("لا يهم");
  });

  it("zoneName gives the zone in the visitor's language and falls back to the other one", () => {
    const [lot] = rankedReply().ranked;
    expect(zoneName(lot, "fr")).toBe("Zone A");
    expect(zoneName(lot, "ar")).toBe("المنطقة أ");
    expect(zoneName({ ...lot, zone_name_ar: null }, "ar")).toBe("Zone A");
    expect(zoneName({ ...lot, zone_name_fr: null }, "fr")).toBe("المنطقة أ");
    expect(zoneName({ ...lot, zone_name_fr: null, zone_name_ar: null }, "fr")).toBe("");
  });

  it("newDeviceId draws 24 characters that match the API pattern", () => {
    expect(newDeviceId()).toMatch(DEVICE_ID_PATTERN);
    expect(newDeviceId(() => 0)).toBe("A".repeat(24));
    expect(newDeviceId(() => 0.999999)).toBe("-".repeat(24));
  });
});
