import { describe, expect, it } from "vitest";
import { deadlineGauge, lotNumber } from "@/lib/dashboard";

describe("deadlineGauge", () => {
  it.each([
    [-30, 1],
    [0, 1],
    [120, 0],
    [200, 0],
    [60, 0.5],
    [1, 1 - 1 / 120],
  ])("%i days left fills %f", (days, expected) => expect(deadlineGauge(days)).toBeCloseTo(expected));
});

describe("lotNumber", () => {
  it.each([
    ["11", null],
    ["11.2", 2],
    ["4.10", 10],
    ["4.", null],
    ["4.x", null],
  ])("%s gives %s", (id, expected) => expect(lotNumber(id)).toBe(expected));
});
