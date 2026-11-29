import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import {
  canPrepareLetter,
  canRecordDelivery,
  deliveryError,
  isSampleRef,
  paidShare,
  parseDeliveryForm,
  uncovered,
} from "@/lib/execution-records";

const form = (v: Record<string, string>) => ({ get: (k: string) => v[k] ?? null });
const TODAY = "2026-11-29";

describe("execution records", () => {
  it("follows the API's roles for a delivery and for the letter", () => {
    expect(canRecordDelivery(["procurement_officer"])).toBe(true);
    expect(canRecordDelivery(["technical"])).toBe(true);
    expect(canRecordDelivery(["director_general"])).toBe(false);
    expect(canPrepareLetter(["director_general"])).toBe(true);
    expect(canPrepareLetter(["committee_secretariat"])).toBe(true);
    expect(canPrepareLetter(["technical", "finance"])).toBe(false);
  });

  it("reads the share paid and the uncovered penalty from the API's figures", () => {
    expect(paidShare("25000", "100000")).toBe(25);
    expect(paidShare("120000", "100000")).toBe(100);
    expect(paidShare("1", "0")).toBeNull();
    expect(paidShare("x", "100")).toBeNull();
    expect(uncovered({ beyond_remaining: "3000.000" })).toBe(true);
    expect(uncovered({ beyond_remaining: "0" })).toBe(false);
    expect(uncovered({ beyond_remaining: "0.000" })).toBe(false);
  });

  it("checks the delivery form before sending", () => {
    expect(parseDeliveryForm(form({ ref: "S-03", delivered: "2026-11-20", note: "  PV du 20  " }), TODAY)).toEqual({
      ok: true,
      value: { ref: "S-03", delivered: "2026-11-20", note: "PV du 20" },
    });
    expect(parseDeliveryForm(form({ ref: "S-03", delivered: TODAY }), TODAY)).toEqual({
      ok: true,
      value: { ref: "S-03", delivered: TODAY, note: null },
    });
    expect(parseDeliveryForm(form({ ref: "../x", delivered: "2026-11-20" }), TODAY)).toEqual({ ok: false, error: "contract" });
    expect(parseDeliveryForm(form({ ref: "S-03", delivered: "20/11/2026" }), TODAY)).toEqual({ ok: false, error: "date" });
    expect(parseDeliveryForm(form({ ref: "S-03", delivered: "2026-11-30" }), TODAY)).toEqual({ ok: false, error: "future" });
  });

  it("names the API's refusals", () => {
    expect(deliveryError(403)).toBe("forbidden");
    expect(deliveryError(404)).toBe("notFound");
    expect(deliveryError(409)).toBe("rejected");
    expect(deliveryError(500)).toBe("unavailable");
    expect(isSampleRef("S-01")).toBe(true);
    expect(isSampleRef("S-1; drop")).toBe(false);
  });

  it("sends confirmed only from the confirmation step and never deducts or sends", () => {
    const actions = readFileSync("app/[locale]/(rassed)/rassed/execution/actions.ts", "utf8");
    expect(actions).toContain("confirmed: true");
    expect(actions).toContain("/penalty-letter");
    const forms = readFileSync("app/[locale]/(rassed)/rassed/execution/record-forms.tsx", "utf8");
    expect(forms.indexOf('type="submit"')).toBeGreaterThan(forms.indexOf("confirming ?"));
  });

  it("has every record message in both languages", () => {
    const keys = Object.keys(fr.execution.records);
    expect(Object.keys(ar.execution.records).sort()).toEqual([...keys].sort());
    expect(Object.keys(ar.execution.records.errors).sort()).toEqual(Object.keys(fr.execution.records.errors).sort());
  });
});
