import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { MAX_TURN_BYTES, MAX_TURN_SECONDS, VOICE_NOTICE_VERSION, heardText } from "@/lib/voice-turn";

const settings = readFileSync(join(__dirname, "../../platform/modules/voice/settings.py"), "utf8");

describe("the turn limits and the notice version agree with the platform", () => {
  it("MAX_TURN_BYTES is the platform's max_turn_bytes() at its default utterance length", () => {
    const seconds = Number(/max_utterance_s: float = Field\(([\d.]+),/.exec(settings)?.[1]);
    expect(seconds).toBe(MAX_TURN_SECONDS);
    expect(MAX_TURN_BYTES).toBe(44 + 2 * 16000 * seconds);
    expect(MAX_TURN_BYTES).toBe(960044);
  });

  it("the notice version sent is the platform's consent_notice_version default", () => {
    expect(/consent_notice_version: str = "([^"]+)"/.exec(settings)?.[1]).toBe(VOICE_NOTICE_VERSION);
  });
});

describe("heardText", () => {
  it("returns the text only for a heard turn", () => {
    expect(heardText({ outcome: "heard", text: "les alertes" })).toBe("les alertes");
  });

  it.each([
    ["consent_required"],
    ["empty_audio"],
    ["too_long"],
    ["unsupported_audio"],
    ["voice_not_allowed"],
    ["stt_unavailable"],
    ["nothing_heard"],
  ])("returns null for %s even when a text is present", (outcome) => {
    expect(heardText({ outcome, text: "les alertes" })).toBeNull();
  });

  it.each([[null], ["heard"], [42], [{}], [{ outcome: "heard" }], [{ outcome: "heard", text: 3 }], [{ outcome: "heard", text: "  " }]])(
    "returns null for the odd shape %j",
    (body) => {
      expect(heardText(body)).toBeNull();
    },
  );
});
