import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import { forcedCount, forcedState, isMascotState, MASCOT_STATES, readMinimized, writeMinimized } from "@/components/RassedMascot";

import { translatorFor } from "./phase-two-render";

describe("Rassed mascot", () => {
  it("test_query_param_forces_a_known_state_only", () => {
    expect(forcedState("?mascot=success")).toBe("success");
    expect(forcedState("?tab=1&mascot=thinking")).toBe("thinking");
    expect(forcedState("?mascot=dancing")).toBeNull();
    expect(forcedState("")).toBeNull();
    expect(MASCOT_STATES.every(isMascotState)).toBe(true);
    expect(forcedCount("?mascot=warning&count=3")).toBe(3);
    expect(forcedCount("?count=-1")).toBeNull();
    expect(forcedCount("?count=abc")).toBeNull();
  });

  it("test_minimized_choice_round_trips_and_survives_a_broken_storage", () => {
    const store = new Map<string, string>();
    const storage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) };
    expect(readMinimized(storage)).toBeNull();
    writeMinimized(storage, true);
    expect(readMinimized(storage)).toBe(true);
    writeMinimized(storage, false);
    expect(readMinimized(storage)).toBe(false);

    const broken = {
      getItem: () => {
        throw new Error("SecurityError");
      },
      setItem: () => {
        throw new Error("QuotaExceededError");
      },
    };
    expect(readMinimized(broken)).toBeNull();
    expect(() => writeMinimized(broken, true)).not.toThrow();
    expect(readMinimized(undefined)).toBeNull();
  });

  it("test_every_state_has_a_text_in_french_and_arabic_with_the_count", () => {
    for (const locale of ["fr", "ar"] as const) {
      const t = translatorFor(locale);
      for (const state of MASCOT_STATES) expect(t(`rassed.${state}`, { count: 0 })).not.toMatch(/^rassed\./);
      expect(t("rassed.warning", { count: 3 })).toMatch(/^3 /);
    }
    expect(translatorFor("fr")("rassed.success")).toContain("TUNEPS");
  });

  it("test_every_pose_is_a_png_with_an_alpha_channel", () => {
    for (const pose of ["welcome", "thinking", "success", "warning", "explaining"]) {
      const png = readFileSync(`public/brand/${pose}.png`);
      expect(png.subarray(1, 4).toString("latin1")).toBe("PNG");
      expect(png[25]).toBe(6); // colour type 6 = RGBA: real transparency, not a painted background
    }
  });
});
