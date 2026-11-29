import { describe, expect, it } from "vitest";

import { ASK_MAX, ASK_STATUSES, cleanAskQuestion, metricText, parseAskAnswer } from "@/lib/rassed-ask";

const metric = (id = "late_tenders") => ({
  id,
  name_fr: "Appels d’offres en retard",
  name_ar: "طلبات العروض المتأخرة",
  definition_fr: "def fr",
  definition_ar: "تعريف",
  unit_fr: "appels d’offres",
  unit_ar: "طلب عروض",
  filters: ["governorate", "zone", "procedure", "step", "period"],
  risk: false,
});

const answer = (over: Record<string, unknown> = {}) => ({
  status: "answered",
  as_of: "2026-11-29",
  metric: metric(),
  filters: { governorate: { code: 1, fr: "Gov-A", ar: "ولاية" }, zone: null, procedure: null, step: null, start: null, end: null },
  value: 4,
  lots: 5,
  forecast: null,
  label: "observé",
  unknown_terms: [],
  candidates: [],
  available_metrics: [metric()],
  governorates: [],
  ...over,
});

const none = { value: null, lots: null, forecast: null, metric: null, label: null };

describe("parseAskAnswer", () => {
  it("accepts an answered count", () => {
    const parsed = parseAskAnswer(answer())!;
    expect(parsed).toMatchObject({ status: "answered", value: 4, lots: 5, label: "observé" });
    expect(parsed.filters.governorate?.fr).toBe("Gov-A");
  });

  it("accepts a zero and a mean", () => {
    expect(parseAskAnswer(answer({ value: 0, lots: 0 }))!.value).toBe(0);
    expect(parseAskAnswer(answer({ value: 12.5 }))!.value).toBe(12.5);
  });

  it("accepts an answered forecast without a value", () => {
    const forecast = { lots: 2, forecast_lots: 2, not_forecast: {}, p10: "2027-01-01", p50: "2027-02-01", p90: "2027-03-01", simulated: true, label: "simulé", thin_steps: ["signature_date"] };
    const parsed = parseAskAnswer(answer({ metric: metric("completion_forecast"), value: null, lots: null, forecast, label: "simulé" }))!;
    expect(parsed.forecast?.p50).toBe("2027-02-01");
  });

  it("accepts every non-answered status with no number", () => {
    for (const status of ASK_STATUSES.filter((s) => s !== "answered")) {
      expect(parseAskAnswer(answer({ status, ...none, unknown_terms: ["x"] }))!.status).toBe(status);
    }
  });

  it("accepts the governorate list on unknown_place", () => {
    const p = answer({ status: "unknown_place", ...none, governorates: [{ code: 2, fr: "Gov-B", ar: "ولاية ب" }] });
    expect(parseAskAnswer(p)!.governorates).toHaveLength(1);
  });

  it("rejects an unknown status or metric id", () => {
    expect(parseAskAnswer(answer({ status: "maybe" }))).toBeNull();
    expect(parseAskAnswer(answer({ metric: metric("payments_late") }))).toBeNull();
    expect(parseAskAnswer(answer({ available_metrics: [metric("nope")] }))).toBeNull();
  });

  it("rejects a non-ISO as_of", () => {
    for (const bad of ["29/11/2026", "2026-13-01", "", 5]) expect(parseAskAnswer(answer({ as_of: bad }))).toBeNull();
  });

  it("rejects a number on any status other than answered", () => {
    for (const status of ASK_STATUSES.filter((s) => s !== "answered")) {
      expect(parseAskAnswer(answer({ status, ...none, value: 3 }))).toBeNull();
      expect(parseAskAnswer(answer({ status, ...none, lots: 3 }))).toBeNull();
    }
    const forecast = { lots: 1, forecast_lots: 0, not_forecast: {}, p10: null, p50: null, p90: null, simulated: false, label: null, thin_steps: [] };
    expect(parseAskAnswer(answer({ status: "not_understood", ...none, forecast }))).toBeNull();
  });

  it("rejects an answered payload with no metric or no number", () => {
    expect(parseAskAnswer(answer({ metric: null }))).toBeNull();
    expect(parseAskAnswer(answer({ value: null, lots: null }))).toBeNull();
  });

  it("rejects a bad filter step or period", () => {
    const f = { governorate: null, zone: null, procedure: null, step: "signed", start: null, end: null };
    expect(parseAskAnswer(answer({ filters: f }))).toBeNull();
    expect(parseAskAnswer(answer({ filters: { ...f, step: null, start: "2026-13" } }))).toBeNull();
  });
});

describe("cleanAskQuestion", () => {
  it("keeps 500 characters and trims", () => {
    expect(cleanAskQuestion("a".repeat(ASK_MAX))).toBe("a".repeat(500));
    expect(cleanAskQuestion("  combien ?  ")).toBe("combien ?");
  });
  it("refuses 501 characters", () => {
    expect(cleanAskQuestion("a".repeat(ASK_MAX + 1))).toBe("too_long");
  });
  it("refuses whitespace only and non-strings", () => {
    expect(cleanAskQuestion("  \n\t ")).toBe("empty");
    expect(cleanAskQuestion(null)).toBe("empty");
  });
});

describe("metricText", () => {
  it("picks the language of the reader", () => {
    const m = parseAskAnswer(answer())!.metric!;
    expect(metricText(m, "fr")).toEqual({ name: "Appels d’offres en retard", definition: "def fr", unit: "appels d’offres" });
    expect(metricText(m, "ar")).toEqual({ name: "طلبات العروض المتأخرة", definition: "تعريف", unit: "طلب عروض" });
  });
});
