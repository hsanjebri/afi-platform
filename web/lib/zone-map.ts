import type { Dir } from "@/lib/chart-scale";
import type { GovernorateProgress } from "@/lib/rassed-phase-two";

/**
 * The zone progress map: a tile grid of the 24 governorates of Tunisia (#77, decision D7). The layout is a fixed
 * sketch of the country, north at the top and west on the left: a cheap, testable view with no map asset and no
 * external dependency. Exact geography (GeoJSON) is a follow-up.
 */

export type Tile = { row: number; col: number };

export const GOVERNORATE_TILES: Record<string, Tile> = {
  بنزرت: { row: 0, col: 3 },
  جندوبة: { row: 1, col: 1 },
  باجة: { row: 1, col: 2 },
  منوبة: { row: 1, col: 3 },
  أريانة: { row: 1, col: 4 },
  الكاف: { row: 2, col: 1 },
  سليانة: { row: 2, col: 2 },
  تونس: { row: 2, col: 4 },
  نابل: { row: 2, col: 5 },
  القصرين: { row: 3, col: 1 },
  زغوان: { row: 3, col: 3 },
  "بن عروس": { row: 3, col: 4 },
  "سيدي بوزيد": { row: 4, col: 2 },
  القيروان: { row: 4, col: 3 },
  سوسة: { row: 4, col: 4 },
  المنستير: { row: 4, col: 5 },
  قفصة: { row: 5, col: 1 },
  المهدية: { row: 5, col: 5 },
  توزر: { row: 6, col: 0 },
  صفاقس: { row: 6, col: 5 },
  قبلي: { row: 7, col: 2 },
  قابس: { row: 7, col: 4 },
  مدنين: { row: 8, col: 5 },
  تطاوين: { row: 9, col: 4 },
};
export const GRID_ROWS = 10;
export const GRID_COLS = 6;

const TATWEEL = /ـ/g;
const DIACRITICS = /[ً-ٰٟ]/g;
const GOVERNORATE_WORD = /^ولاية\s+/;

/** The spelling a governorate is looked up by: no tatweel or vowel marks, one alef, one teh marbuta, one yeh. */
export function normaliseGovernorate(name: string): string {
  return name
    .trim()
    .replace(/\s+/g, " ")
    .replace(TATWEEL, "")
    .replace(DIACRITICS, "")
    .replace(GOVERNORATE_WORD, "")
    .replace(/[أإآ]/g, "ا")
    .replace(/ة/g, "ه")
    .replace(/ى/g, "ي");
}

const BY_NORMAL = new Map(Object.entries(GOVERNORATE_TILES).map(([name, tile]) => [normaliseGovernorate(name), { name, tile }]));

export type PlacedGovernorate = { name: string; tile: Tile; entry: GovernorateProgress };

/**
 * Puts each governorate on its tile. One that is unknown, empty or spelt in a way the normaliser does not reach goes
 * to `unplaced`, so it is still shown. When two entries land on one tile the first keeps it and the other goes to
 * `unplaced` with its own counts: nothing is added together here.
 */
export function placeGovernorates(list: GovernorateProgress[]): { placed: PlacedGovernorate[]; unplaced: GovernorateProgress[] } {
  const placed: PlacedGovernorate[] = [];
  const unplaced: GovernorateProgress[] = [];
  const taken = new Set<string>();
  for (const entry of list) {
    const found = entry.governorate === null ? undefined : BY_NORMAL.get(normaliseGovernorate(entry.governorate));
    if (!found || taken.has(found.name)) {
      unplaced.push(entry);
      continue;
    }
    taken.add(found.name);
    placed.push({ name: found.name, tile: found.tile, entry });
  }
  return { placed, unplaced };
}

/** The grid column (1-based, for CSS) of a tile: the columns are mirrored in a right-to-left page. */
export function tileColumn(tile: Tile, dir: Dir): number {
  return (dir === "rtl" ? GRID_COLS - 1 - tile.col : tile.col) + 1;
}

/** The grid row (1-based, for CSS). */
export function tileRow(tile: Tile): number {
  return tile.row + 1;
}
