import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import { canReadMorning, isMorningView, sentences } from "@/lib/morning";

const view = {
  as_of: "2026-11-29",
  text: "Bonjour. Deux lots sont critiques. Les décisions restent à valider.",
  est_seconds: 5,
  truncated: false,
  facts: { critical_total: 2, new_alerts: [], turned_critical: [], uncomputed_total: 0 },
};

describe("morning briefing", () => {
  it("only the Director General reads it", () => {
    expect(canReadMorning(["director_general"])).toBe(true);
    expect(canReadMorning(["procurement_officer"])).toBe(false);
    expect(canReadMorning([])).toBe(false);
  });

  it("accepts the API shape and refuses others", () => {
    expect(isMorningView(view)).toBe(true);
    expect(isMorningView({ ...view, text: 3 })).toBe(false);
    expect(isMorningView({ ...view, facts: null })).toBe(false);
    expect(isMorningView(null)).toBe(false);
  });

  it("splits the text into sentences", () => {
    expect(sentences(view.text)).toEqual(["Bonjour.", "Deux lots sont critiques.", "Les décisions restent à valider."]);
    expect(sentences("  ")).toEqual([]);
  });

  it("is named in both languages", () => {
    for (const k of ["title", "listen", "pause", "unavailable", "frenchOnly"] as const) {
      expect(fr.morning[k]).toBeTruthy();
      expect(ar.morning[k]).toBeTruthy();
    }
  });
});
