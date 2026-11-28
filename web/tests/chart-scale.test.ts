import { describe, expect, it } from "vitest";

import {
  dayScale,
  dialArc,
  dialPoint,
  linearScale,
  monthTicks,
  niceMax,
  spanRect,
  textAnchor,
} from "../lib/chart-scale";

describe("day and linear scales", () => {
  it("test_rtl_earlier_date_is_to_the_right", () => {
    const x = dayScale("2026-01-01", "2026-12-31", 0, 365, "rtl");
    expect(x("2026-02-01")).toBeGreaterThan(x("2026-06-01"));
    expect(x("2026-01-01")).toBeCloseTo(365);
    expect(x("2027-01-01")).toBeCloseTo(0);
  });

  it("ltr is the reverse: an earlier date is to the left", () => {
    const x = dayScale("2026-01-01", "2026-12-31", 0, 365, "ltr");
    expect(x("2026-02-01")).toBeLessThan(x("2026-06-01"));
    expect(x("2026-01-01")).toBeCloseTo(0);
  });

  it("single-day domain does not divide by zero", () => {
    const x = dayScale("2026-03-01", "2026-03-01", 0, 100, "ltr");
    expect(Number.isFinite(x("2026-03-01"))).toBe(true);
    const l = linearScale(5, 5, 0, 100, "rtl");
    expect(Number.isFinite(l(5))).toBe(true);
  });

  it("linearScale reverses its range in rtl", () => {
    expect(linearScale(0, 10, 0, 100, "ltr")(2)).toBeCloseTo(20);
    expect(linearScale(0, 10, 0, 100, "rtl")(2)).toBeCloseTo(80);
  });
});

describe("spanRect", () => {
  it("never negative and one day wide for a one-day span", () => {
    for (const dir of ["ltr", "rtl"] as const) {
      const x = dayScale("2026-01-01", "2026-01-31", 0, 310, dir);
      const r = spanRect({ start: "2026-01-10", end: "2026-01-10" }, x);
      expect(r.width).toBeCloseTo(10);
      expect(r.x).toBeGreaterThanOrEqual(0);
      const long = spanRect({ start: "2026-01-05", end: "2026-01-20" }, x);
      expect(long.width).toBeCloseTo(160);
    }
  });

  it("is at least one pixel wide on a very wide domain", () => {
    const x = dayScale("2026-01-01", "2030-12-31", 0, 100, "ltr");
    expect(spanRect({ start: "2026-01-10", end: "2026-01-10" }, x).width).toBe(1);
  });
});

describe("ticks and labels", () => {
  it("monthTicks lists first days of months inside the range", () => {
    expect(monthTicks("2026-01-15", "2026-04-01")).toEqual(["2026-02-01", "2026-03-01", "2026-04-01"]);
    expect(monthTicks("2026-11-01", "2027-01-31")).toEqual(["2026-11-01", "2026-12-01", "2027-01-01"]);
  });

  it("niceMax rounds up to 1, 2, 5 times a power of ten", () => {
    expect(niceMax(0)).toBe(1);
    expect(niceMax(1)).toBe(1);
    expect(niceMax(3)).toBe(5);
    expect(niceMax(7)).toBe(10);
    expect(niceMax(21)).toBe(50);
    expect(niceMax(120)).toBe(200);
  });

  it("textAnchor flips in rtl", () => {
    expect(textAnchor("ltr", "start")).toBe("start");
    expect(textAnchor("ltr", "end")).toBe("end");
    expect(textAnchor("rtl", "start")).toBe("end");
    expect(textAnchor("rtl", "end")).toBe("start");
  });
});

describe("dial", () => {
  it("test_dial_arc_mirrors_in_rtl", () => {
    const l = dialPoint(0.4959, "ltr", 100, 100, 80);
    const r = dialPoint(0.4959, "rtl", 100, 100, 80);
    expect(r.x - 100).toBeCloseTo(-(l.x - 100), 2);
    expect(r.y).toBeCloseTo(l.y, 2);
    expect(dialPoint(0, "ltr", 100, 100, 80).x).toBeCloseTo(20);
    expect(dialPoint(0, "rtl", 100, 100, 80).x).toBeCloseTo(180);
    const arcL = dialArc(0.4959, "ltr", 100, 100, 80);
    const arcR = dialArc(0.4959, "rtl", 100, 100, 80);
    expect(arcL).toMatch(/^M 20 100 A 80 80 0 0 1 /);
    expect(arcR).toMatch(/^M 180 100 A 80 80 0 0 0 /);
  });

  it("uses the large-arc flag past the half", () => {
    expect(dialArc(0.9917, "ltr", 100, 100, 80)).toMatch(/A 80 80 0 1 1 /);
  });

  it("points for 0.4959 and 0.9917 differ from those for 0.5 and 1.0", () => {
    for (const dir of ["ltr", "rtl"] as const) {
      expect(dialPoint(0.4959, dir, 100, 100, 80)).not.toEqual(dialPoint(0.5, dir, 100, 100, 80));
      expect(dialPoint(0.9917, dir, 100, 100, 80)).not.toEqual(dialPoint(1, dir, 100, 100, 80));
    }
  });
});
