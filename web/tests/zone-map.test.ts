import { describe, expect, it } from "vitest";

import { GOVERNORATE_SHAPES, MAP_HEIGHT, MAP_WIDTH } from "@/lib/tunisia-map";
import { CALLOUTS, lotShare, normaliseGovernorate, placeGovernorates, VIEW_WIDTH } from "@/lib/zone-map";
import type { GovernorateProgress } from "@/lib/rassed-phase-two";

const entry = (governorate: string | null, lots = 1): GovernorateProgress => ({
  governorate,
  lots,
  signed: 0,
  open: lots,
  expired: 0,
  unsuccessful: 0,
  validated: 0,
  proposed: 0,
  zones: [],
});

describe("governorate map", () => {
  it("has the 24 governorates once each, every label point inside the map", () => {
    expect(GOVERNORATE_SHAPES).toHaveLength(24);
    expect(new Set(GOVERNORATE_SHAPES.map((g) => g.name)).size).toBe(24);
    for (const g of GOVERNORATE_SHAPES) {
      expect(g.d.startsWith("M")).toBe(true);
      expect(g.x).toBeGreaterThan(0);
      expect(g.x).toBeLessThan(MAP_WIDTH);
      expect(g.y).toBeGreaterThan(0);
      expect(g.y).toBeLessThan(MAP_HEIGHT);
    }
  });

  it("keeps north at the top: بنزرت above صفاقس above تطاوين", () => {
    const y = (name: string) => GOVERNORATE_SHAPES.find((g) => g.name === name)!.y;
    expect(y("بنزرت")).toBeLessThan(y("صفاقس"));
    expect(y("صفاقس")).toBeLessThan(y("تطاوين"));
  });

  it("puts callout labels only for known governorates, in the margin east of the map", () => {
    const names = new Set(GOVERNORATE_SHAPES.map((g) => g.name));
    for (const [name, at] of Object.entries(CALLOUTS)) {
      expect(names.has(name)).toBe(true);
      expect(at.x).toBeLessThan(VIEW_WIDTH);
    }
  });

  it("shares the fill on the busiest governorate, 0 for none", () => {
    expect(lotShare(0, 5)).toBe(0);
    expect(lotShare(5, 5)).toBe(1);
    expect(lotShare(1, 3)).toBe(0.33);
    expect(lotShare(2, 0)).toBe(0);
  });

  it("normalises tatweel, hamza, teh marbuta, vowel marks and the word 'wilaya'", () => {
    expect(normaliseGovernorate("  بنزــرت ")).toBe(normaliseGovernorate("بنزرت"));
    expect(normaliseGovernorate("أريانة")).toBe(normaliseGovernorate("اريانه"));
    expect(normaliseGovernorate("إريانة")).toBe(normaliseGovernorate("آريانة"));
    expect(normaliseGovernorate("ولاية تونس")).toBe(normaliseGovernorate("تونس"));
    expect(normaliseGovernorate("بِنزَرت")).toBe(normaliseGovernorate("بنزرت"));
    expect(normaliseGovernorate("بن   عروس")).toBe(normaliseGovernorate("بن عروس"));
  });

  it("places بنزرت with a tatweel, and a hamza variant of أريانة", () => {
    const { placed, unplaced } = placeGovernorates([entry("بنزــرت"), entry("اريانة"), entry("تونس")]);
    expect(unplaced).toEqual([]);
    expect(placed.map((p) => p.name)).toEqual(["بنزرت", "أريانة", "تونس"]);
    expect(placed[0].shape).toBe(GOVERNORATE_SHAPES.find((g) => g.name === "بنزرت"));
  });

  it("sends an unknown name and an unknown governorate (null) to the unplaced list", () => {
    const { placed, unplaced } = placeGovernorates([entry("بنزرت", 2), entry("مكان غير معروف", 3), entry(null, 4)]);
    expect(placed.map((p) => p.name)).toEqual(["بنزرت"]);
    expect(unplaced.map((u) => [u.governorate, u.lots])).toEqual([
      ["مكان غير معروف", 3],
      [null, 4],
    ]);
  });

  it("keeps the counts of a second spelling of a placed governorate apart, adding nothing", () => {
    const { placed, unplaced } = placeGovernorates([entry("بنزرت", 2), entry("بنزــرت", 5)]);
    expect(placed).toHaveLength(1);
    expect(placed[0].entry.lots).toBe(2);
    expect(unplaced.map((u) => u.lots)).toEqual([5]);
  });

});
