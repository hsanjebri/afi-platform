import { describe, expect, it } from "vitest";

import { parseForecast } from "@/lib/rassed-forecast";

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

const range = (over: Record<string, unknown> = {}) => ({
  lots: 3,
  forecast_lots: 2,
  not_forecast: { expired: 1 },
  p10: "2027-01-10",
  p50: "2027-02-01",
  p90: "2027-03-15",
  simulated: true,
  label: "simulé",
  thin_steps: ["signature_date"],
  ...over,
});

const payload = (over: Record<string, unknown> = {}) => ({
  as_of: "2026-11-29",
  risk_access: "full",
  zones: [{ governorate: "Zone-A", zone: "Z1", lots: 3, open_lots: 3, forecast: range() }],
  applied: { start: null, end: null, zone: null, procedure: null, directorate: null, lots_total: 3, lots_selected: 3, undated_excluded: 0 },
  n_runs: 2000,
  seed: 7,
  thin_threshold: 5,
  ...over,
});

describe("parseForecast", () => {
  it("accepts the contract shape", () => {
    const parsed = parseForecast(payload())!;
    expect(parsed.zones[0].forecast).toMatchObject({ p10: "2027-01-10", p90: "2027-03-15", simulated: true, label: "simulé" });
    expect(parsed.zones[0].forecast.not_forecast).toEqual({ expired: 1 });
    expect(parsed.n_runs).toBe(2000);
  });

  it("accepts every skip reason", () => {
    const all = { not_open: 1, expired: 1, missing_dates: 1, out_of_order: 1, inconsistent: 1, simulation_error: 1 };
    const p = payload({ zones: [{ governorate: null, zone: "UNSET", lots: 6, open_lots: 0, forecast: range({ lots: 6, forecast_lots: 0, not_forecast: all, p10: null, p50: null, p90: null, simulated: false, label: null, thin_steps: [] }) }] });
    expect(parseForecast(p)!.zones[0].forecast.not_forecast).toEqual(all);
  });

  it("accepts a restricted reader with no zone and no setting", () => {
    const parsed = parseForecast(payload({ risk_access: "restricted", zones: [], n_runs: null, seed: null, thin_threshold: null }))!;
    expect(parsed.zones).toEqual([]);
    expect(parsed.n_runs).toBeNull();
  });

  it("rejects a restricted payload that carries zones", () => {
    expect(parseForecast(payload({ risk_access: "restricted" }))).toBeNull();
  });

  it("rejects an unknown skip reason", () => {
    const p = clone(payload());
    (p.zones[0].forecast.not_forecast as Record<string, number>) = { bogus: 1 };
    expect(parseForecast(p)).toBeNull();
  });

  it("rejects a non-ISO date", () => {
    for (const bad of ["29/11/2026", "2027-02-30", "2027-1-1"]) {
      const p = clone(payload());
      p.zones[0].forecast.p50 = bad;
      expect(parseForecast(p)).toBeNull();
    }
    expect(parseForecast(payload({ as_of: "yesterday" }))).toBeNull();
  });

  it("rejects a date on a range without a forecast lot, and a missing one with lots", () => {
    const p1 = payload({ zones: [{ governorate: null, zone: "Z", lots: 1, open_lots: 1, forecast: range({ forecast_lots: 0 }) }] });
    expect(parseForecast(p1)).toBeNull();
    const p2 = payload({ zones: [{ governorate: null, zone: "Z", lots: 1, open_lots: 1, forecast: range({ p50: null }) }] });
    expect(parseForecast(p2)).toBeNull();
  });

  it("rejects a simulated range without its label and an unknown risk access", () => {
    const p = payload({ zones: [{ governorate: null, zone: "Z", lots: 1, open_lots: 1, forecast: range({ label: null }) }] });
    expect(parseForecast(p)).toBeNull();
    expect(parseForecast(payload({ risk_access: "none" }))).toBeNull();
  });

  it("rejects non-objects", () => {
    for (const bad of [null, "x", 3, []]) expect(parseForecast(bad)).toBeNull();
  });
});
