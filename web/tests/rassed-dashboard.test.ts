import { describe, expect, it } from "vitest";
import {
  HEADING_KEYS,
  dashboardHref,
  headingValues,
  parseDashboardQuery,
  type Heading,
} from "@/lib/rassed-dashboard";

const tStep = (step: string) => `T(${step})`;

describe("parseDashboardQuery", () => {
  it("keeps valid values", () => {
    const r = parseDashboardQuery({ start: "2026-01", end: "2026-12", zone: "Nord", procedure: "unset", step: "open_offers" });
    expect(r.query.toString()).toBe("start=2026-01&end=2026-12&zone=Nord&procedure=unset");
    expect(r.step).toBe("open_offers");
    expect(r.invalid).toEqual([]);
  });

  it("accepts URLSearchParams", () => {
    const r = parseDashboardQuery(new URLSearchParams("start=2026-01&directorate=unset"));
    expect(r.query.get("directorate")).toBe("unset");
  });

  it("drops an invalid month and reports it", () => {
    const r = parseDashboardQuery({ start: "2026-13", end: "2026-05" });
    expect(r.query.has("start")).toBe(false);
    expect(r.query.get("end")).toBe("2026-05");
    expect(r.invalid).toEqual(["start"]);
  });

  it("drops an inverted range", () => {
    const r = parseDashboardQuery({ start: "2026-06", end: "2026-05" });
    expect(r.query.toString()).toBe("");
    expect(r.invalid).toContain("range");
  });

  it("allows 36 months and refuses 37", () => {
    expect(parseDashboardQuery({ start: "2024-01", end: "2026-12" }).invalid).toEqual([]);
    const r = parseDashboardQuery({ start: "2024-01", end: "2027-01" });
    expect(r.invalid).toContain("range");
    expect(r.query.toString()).toBe("");
  });

  it("falls back to launch on an unknown step and never sends it", () => {
    const r = parseDashboardQuery({ step: "nope" });
    expect(r.step).toBe("launch");
    expect(r.query.has("step")).toBe(false);
    expect(r.invalid).toEqual(["step"]);
    expect(parseDashboardQuery({}).step).toBe("launch");
  });

  it("drops values longer than 100 characters", () => {
    const r = parseDashboardQuery({ zone: "x".repeat(101) });
    expect(r.query.has("zone")).toBe(false);
    expect(r.invalid).toEqual(["zone"]);
  });
});

describe("dashboardHref", () => {
  it("keeps the other parameters and replaces one key", () => {
    const href = dashboardHref("fr", { start: "2026-01", zone: "Nord" }, { zone: "Sud" });
    expect(href).toBe("/fr/rassed?start=2026-01&zone=Sud");
  });

  it("removes a key set to null and drops the query string when empty", () => {
    expect(dashboardHref("ar", { zone: "Nord" }, { zone: null })).toBe("/ar/rassed");
  });
});

describe("headingValues", () => {
  it("test_heading_counts_stay_numbers", () => {
    const heading: Heading = {
      key: "durations.slowest",
      params: { step: "evaluation", median: 1000, cases: 1234 },
    };
    const v = headingValues(heading, "fr", tStep);
    expect(typeof v.median).toBe("number");
    expect(typeof v.cases).toBe("number");
    expect(v.median).toBe(1000);
    expect(v.step).toBe("T(evaluation)");
  });

  it("formats month and date params by locale", () => {
    const heading: Heading = { key: "signed.progress", params: { signed: 2, plannedToDate: 5, atMonth: "2026-06" } };
    expect(headingValues(heading, "fr", tStep).atMonth).toBe("juin 2026");
    expect(headingValues(heading, "ar", tStep).atMonth).toContain("2026");
    const dated = { key: "timeline.expired", params: { someDate: "2026-03-01" } } as unknown as Heading;
    expect(String(headingValues(dated, "fr", tStep).someDate)).toMatch(/^1 /);
  });

  it("lists the 19 heading keys", () => {
    expect(HEADING_KEYS).toHaveLength(19);
    expect(new Set(HEADING_KEYS).size).toBe(19);
  });
});
