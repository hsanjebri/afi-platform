import { describe, expect, it } from "vitest";

import {
  GOVERNORATE_TILES,
  GRID_COLS,
  GRID_ROWS,
  normaliseGovernorate,
  placeGovernorates,
  tileColumn,
  tileRow,
} from "@/lib/zone-map";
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

describe("governorate tiles", () => {
  it("has the 24 governorates on 24 different tiles inside the grid", () => {
    const tiles = Object.values(GOVERNORATE_TILES);
    expect(tiles).toHaveLength(24);
    expect(new Set(tiles.map((t) => `${t.row}:${t.col}`)).size).toBe(24);
    for (const t of tiles) {
      expect(t.row).toBeGreaterThanOrEqual(0);
      expect(t.row).toBeLessThan(GRID_ROWS);
      expect(t.col).toBeGreaterThanOrEqual(0);
      expect(t.col).toBeLessThan(GRID_COLS);
    }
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
    expect(placed[0].tile).toEqual(GOVERNORATE_TILES["بنزرت"]);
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

  it("mirrors the columns in a right-to-left page and leaves the rows alone", () => {
    const tile = GOVERNORATE_TILES["بنزرت"];
    expect(tileColumn(tile, "ltr")).toBe(tile.col + 1);
    expect(tileColumn(tile, "rtl")).toBe(GRID_COLS - tile.col);
    expect(tileColumn({ row: 0, col: 0 }, "rtl")).toBe(GRID_COLS);
    expect(tileColumn({ row: 0, col: GRID_COLS - 1 }, "rtl")).toBe(1);
    expect(tileRow(tile)).toBe(tile.row + 1);
  });
});
