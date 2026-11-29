import { describe, expect, it } from "vitest";

import { parsePhaseTwo } from "@/lib/rassed-phase-two";

import { apiPayload } from "./phase-two-fixture";

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

describe("parsePhaseTwo", () => {
  it("keeps Decimal strings exact as numbers", () => {
    const parsed = parsePhaseTwo(apiPayload())!;
    expect(parsed.penalties.bars[0]).toMatchObject({ ref: "S-03", penalty: 9000, uncapped: 29700, cap: 9000, capped: true });
    expect(parsed.penalties.bars[1]).toMatchObject({ penalty: 67500, cap: 125000, capped: false });
    expect(parsed.penalties.total).toBe(76500);
    expect(parsed.budget.committed_total).toBe(5085000);
    expect(parsed.budget.points.at(-1)).toEqual({ month: "2026-11", committed_cum: 5085000, paid_cum: 3332000 });
  });

  it("keeps committee_load null for a restricted reader", () => {
    const parsed = parsePhaseTwo(apiPayload({ committee_load: null, committee_load_status: "restricted" }))!;
    expect(parsed.committee_load).toBeNull();
    expect(parsed.committee_load_status).toBe("restricted");
    expect(parsed.penalties.bars).toHaveLength(3);
  });

  it("keeps the provenance of each chart", () => {
    const parsed = parsePhaseTwo(apiPayload())!;
    expect([parsed.penalties.basis, parsed.budget.basis, parsed.committee_load!.basis, parsed.zones.basis]).toEqual([
      "sample",
      "sample",
      "simulated",
      "tracking",
    ]);
  });

  it.each(["penalties", "budget", "zones"] as const)("rejects a %s chart with no basis", (name) => {
    const payload = clone(apiPayload()) as Record<string, Record<string, unknown>>;
    delete payload[name].basis;
    expect(parsePhaseTwo(payload)).toBeNull();
  });

  it("rejects a committee load with no basis or the wrong one", () => {
    const missing = clone(apiPayload()) as { committee_load: Record<string, unknown> };
    delete missing.committee_load.basis;
    expect(parsePhaseTwo(missing)).toBeNull();
    const wrong = clone(apiPayload()) as { penalties: Record<string, unknown> };
    wrong.penalties.basis = "tracking";
    expect(parsePhaseTwo(wrong)).toBeNull();
  });

  it("rejects shapes that are not the contract", () => {
    expect(parsePhaseTwo(null)).toBeNull();
    expect(parsePhaseTwo([])).toBeNull();
    expect(parsePhaseTwo({})).toBeNull();
    expect(parsePhaseTwo(apiPayload({ committee_load_status: "later" }))).toBeNull();
    const badNumber = clone(apiPayload()) as { penalties: { bars: Record<string, unknown>[] } };
    badNumber.penalties.bars[0].cap = "n/a";
    expect(parsePhaseTwo(badNumber)).toBeNull();
    const badHeading = clone(apiPayload()) as { budget: { heading: { key: string } } };
    badHeading.budget.heading.key = "budget.unknown";
    expect(parsePhaseTwo(badHeading)).toBeNull();
  });

  it("keeps a governorate that is not known (null) with its zones", () => {
    const parsed = parsePhaseTwo(apiPayload())!;
    expect(parsed.zones.governorates.map((g) => g.governorate)).toEqual(["بنزرت", "تونس", null]);
    expect(parsed.zones).toMatchObject({ unlocated: 4, validated: 3, proposed: 4 });
  });

  it("accepts an empty current practice series", () => {
    const payload = clone(apiPayload()) as { committee_load: { current_practice: unknown[] } };
    payload.committee_load.current_practice = [];
    expect(parsePhaseTwo(payload)!.committee_load!.current_practice).toEqual([]);
  });
});
