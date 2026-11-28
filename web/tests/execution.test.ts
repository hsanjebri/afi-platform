import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import {
  EXECUTION_STATUSES,
  RECOMMENDATION_CODES,
  parsePercent,
  parseQuery,
  ruler,
  statusTone,
} from "@/lib/execution";

describe("parsePercent", () => {
  it("reads French and dotted decimals within 0–100", () => {
    expect(parsePercent("40")).toBe(40);
    expect(parsePercent("40,5")).toBe(40.5);
    expect(parsePercent("65.25")).toBe(65.25);
    expect(parsePercent("0")).toBe(0);
    expect(parsePercent("100")).toBe(100);
  });

  it("refuses values outside 0–100 and anything that is not a number", () => {
    for (const raw of ["100.1", "-1", "101", "abc", "", "4e1", "40%", undefined]) expect(parsePercent(raw)).toBeNull();
  });
});

describe("parseQuery", () => {
  it("a sample contract reference", () => {
    expect(parseQuery({ ref: "S-05" })).toEqual({ mode: "ref", ref: "S-05" });
    expect(parseQuery({ ref: "../x" })).toEqual({ mode: "invalid" });
  });

  it("typed figures, financial optional", () => {
    expect(parseQuery({ p: "40", t: "65" })).toEqual({ mode: "typed", progress: 40, time: 65, financial: null });
    expect(parseQuery({ p: "40", t: "65", f: "" })).toEqual({ mode: "typed", progress: 40, time: 65, financial: null });
    expect(parseQuery({ p: "40", t: "65", f: "30" })).toEqual({ mode: "typed", progress: 40, time: 65, financial: 30 });
  });

  it("nothing asked, or figures to correct", () => {
    expect(parseQuery({})).toEqual({ mode: "none" });
    expect(parseQuery({ p: "140", t: "65" })).toEqual({ mode: "invalid" });
    expect(parseQuery({ p: "40" })).toEqual({ mode: "invalid" });
    expect(parseQuery({ p: "40", t: "65", f: "x" })).toEqual({ mode: "invalid" });
  });
});

describe("ruler", () => {
  it("the jury case: the ruler stretches to the projected 162.5 %", () => {
    const r = ruler({ physical_progress: "40.0", time_consumed: "65.0", projected_total_pct: "162.5" });
    expect(r.span).toBe(162.5);
    expect(r.end).toBe(61.5);            // 100 / 162.5
    expect(r.progress).toBe(24.6);
    expect(r.time).toBe(40);
    expect(r.projected).toBe(100);
    expect(r.gap).toEqual({ from: 24.6, to: 40 });
  });

  it("on track: no gap, the contractual end at the far end", () => {
    const r = ruler({ physical_progress: "70.0", time_consumed: "65.0", projected_total_pct: "92.9" });
    expect(r.span).toBe(100);
    expect(r.end).toBe(100);
    expect(r.gap).toBeNull();
  });

  it("past the end without a projection (no progress)", () => {
    const r = ruler({ physical_progress: "0.0", time_consumed: "120.0", projected_total_pct: null });
    expect(r.span).toBe(120);
    expect(r.projected).toBeNull();
    expect(r.time).toBe(100);
  });
});

describe("status tone", () => {
  it("maps the internal statuses to the AFI tones", () => {
    expect(EXECUTION_STATUSES.map(statusTone)).toEqual(["safe", "watch", "watch", "critical"]);
  });
});

describe("messages", () => {
  const catalogues = { fr: fr.execution, ar: ar.execution } as const;

  it("every status and recommendation code has a French and an Arabic text", () => {
    for (const cat of Object.values(catalogues)) {
      for (const s of EXECUTION_STATUSES) {
        expect(cat.status[s]).toBeTruthy();
        expect(cat.rule[s]).toBeTruthy();
      }
      for (const c of RECOMMENDATION_CODES) expect(cat.reco[c]).toBeTruthy();
    }
  });

  it("the thresholds are called internal, never legal", () => {
    expect(fr.execution.internal).toContain("interne");
    expect(fr.execution.internal).toContain("à valider par l’AFI");
    expect(ar.execution.internal).toContain("داخلية");
  });

  it("the tab exists in both languages", () => {
    expect(fr.rassedNav.execution).toBe("Exécution");
    expect(ar.rassedNav.execution).toBeTruthy();
  });
});

describe("screen", () => {
  const page = readFileSync(
    fileURLToPath(new URL("../app/[locale]/(rassed)/rassed/execution/page.tsx", import.meta.url)),
    "utf8",
  );

  it("shows figures from the API and calls no model", () => {
    expect(page).toContain("/execution/analysis");
    expect(page).not.toMatch(/assistant|inference|briefing/);
  });

  it("mirrors in Arabic through logical properties", () => {
    expect(page).toContain("insetInlineStart");
    expect(page).not.toMatch(/\bleft:|\bright:/);
  });
});
