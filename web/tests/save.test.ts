import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import { atRisk } from "@/lib/risk";
import {
  KNOWN_ALTERNATIVES,
  LEVERS,
  SAVE_STATUSES,
  alternativeKey,
  hasAlternatives,
  orderResults,
  parseTender,
  type SaveResult,
} from "@/lib/save";

const result = (lot_id: string, status: SaveResult["status"], over: Partial<SaveResult> = {}): SaveResult => ({
  lot_id,
  n: Number(lot_id.split(".")[0]),
  status,
  threshold: 0.5,
  current_risk: 0.8,
  current_simulated: true,
  options: [],
  alternatives: [],
  alternatives_kind: "recommendation",
  alternatives_status: "to_confirm",
  evaluated_scenarios: 0,
  label: "simulé",
  assumptions: [],
  ...over,
});

/** The ALTERNATIVES block of platform/modules/proc_or/save.py, Python's adjacent string literals joined. */
function procOrAlternatives(): string {
  const source = readFileSync(fileURLToPath(new URL("../../platform/modules/proc_or/save.py", import.meta.url)), "utf-8");
  const start = source.indexOf("ALTERNATIVES = [");
  const block = source.slice(start, source.indexOf("]", start));
  return block.replace(/"\s+"/g, "");
}

describe("orderResults", () => {
  it("puts the lots needing a decision first: nothing saves them, expired, then saved, then safe", () => {
    const got = orderResults([
      result("12", "already_safe"),
      result("11.2", "saved"),
      result("11.10", "saved"),
      result("13", "expired"),
      result("14", "cannot_save"),
      result("15", "not_open"),
    ]).map((r) => r.lot_id);
    expect(got).toEqual(["14", "13", "11.2", "11.10", "12", "15"]);
  });
});

describe("alternatives", () => {
  it("shows alternatives only when nothing saves the lot or the offers expired", () => {
    const alt = ["Préparer la relance de la consultation si la prolongation n'est pas possible."];
    expect(hasAlternatives(result("1", "cannot_save", { alternatives: alt }))).toBe(true);
    expect(hasAlternatives(result("1", "expired", { alternatives: alt }))).toBe(true);
    expect(hasAlternatives(result("1", "saved", { alternatives: alt }))).toBe(false);
    expect(hasAlternatives(result("1", "cannot_save"))).toBe(false);
  });

  it("knows every alternative proc_or proposes, word for word", () => {
    const block = procOrAlternatives();
    expect(block).toContain("ALTERNATIVES = [");
    expect(block.split('",').length - 1).toBe(Object.keys(KNOWN_ALTERNATIVES).length); // one entry per known text
    for (const text of Object.keys(KNOWN_ALTERNATIVES)) expect(block).toContain(`"${text}"`);
  });

  it("has each known alternative in French and Arabic", () => {
    for (const key of Object.values(KNOWN_ALTERNATIVES)) {
      expect(fr.save.alternative[key as keyof typeof fr.save.alternative]).toBeTruthy();
      expect(ar.save.alternative[key as keyof typeof ar.save.alternative]).toBeTruthy();
    }
    expect(alternativeKey("Un texte que proc_or n'envoie pas.")).toBeNull();
  });

  it("labels them as recommendations to confirm", () => {
    expect(fr.save.alternativesLabel).toMatch(/^Recommandations, à confirmer/);
    expect(ar.save.alternativesLabel).toBeTruthy();
  });
});

describe("route and messages", () => {
  it("accepts a tender number only", () => {
    expect(parseTender("118")).toBe(118);
    expect(parseTender("0")).toBe(0);
    expect(parseTender("11.2")).toBeNull();
    expect(parseTender("abc")).toBeNull();
    expect(parseTender("1234567")).toBeNull();
    expect(parseTender(undefined)).toBeNull();
  });

  it("names every lever and every status in both languages", () => {
    for (const lever of LEVERS) {
      expect(fr.save.lever[lever]).toBeTruthy();
      expect(ar.save.lever[lever]).toBeTruthy();
    }
    for (const status of SAVE_STATUSES) {
      expect(fr.save.status[status]).toBeTruthy();
      expect(ar.save.status[status]).toBeTruthy();
    }
  });

  it("labels the page as simulated", () => {
    expect(fr.save.simulated).toMatch(/^Simulé/);
    expect(ar.save.simulated).toMatch(/^محاكاة/);
  });

  it("links from a dashboard row only when the lot is at risk", () => {
    const lot = { lot_id: "118", n: 118, status: "at_commission", j120: null, days_left: 26, simulated: true, label: "simulé", current_step: "board_date" };
    expect(atRisk({ ...lot, risk: 0.77 })).toBe(true);
    expect(atRisk({ ...lot, risk: 0.3 })).toBe(false);
  });
});
