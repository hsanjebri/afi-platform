import type { GovernorateProgress } from "@/lib/rassed-phase-two";
import { GOVERNORATE_SHAPES, MAP_HEIGHT, MAP_WIDTH, type GovernorateShape } from "@/lib/tunisia-map";

/**
 * The zone progress map: the 24 governorates of Tunisia drawn from their real boundaries (#77, decision D7; the
 * tile grid it replaces was the cheap first step). The shapes are a committed, generated file
 * (scripts/build-tunisia-map.py): no map library and no network call. Geography is never mirrored in a
 * right-to-left page, only the text around it.
 */

/** Governorates too small to hold their label: the label sits in the sea to the east, with a leader line. */
export const CALLOUTS: Record<string, { x: number; y: number }> = {
  منوبة: { x: 292, y: 16 },
  أريانة: { x: 292, y: 34 },
  تونس: { x: 292, y: 52 },
  "بن عروس": { x: 292, y: 100 },
  المنستير: { x: 292, y: 168 },
};

/** The map's view box: the country plus a margin on the east for the callout labels. */
export const VIEW_WIDTH = MAP_WIDTH + 80;
export const VIEW_HEIGHT = MAP_HEIGHT;

const TATWEEL = /ـ/g;
const DIACRITICS = /[ً-ٰٟ]/g;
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

const BY_NORMAL = new Map(GOVERNORATE_SHAPES.map((shape) => [normaliseGovernorate(shape.name), shape]));

export type PlacedGovernorate = { name: string; shape: GovernorateShape; entry: GovernorateProgress };

/**
 * Puts each governorate on its shape. One that is unknown, empty or spelt in a way the normaliser does not reach
 * goes to `unplaced`, so it is still shown. When two entries land on one shape the first keeps it and the other goes
 * to `unplaced` with its own counts: nothing is added together here.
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
    placed.push({ name: found.name, shape: found, entry });
  }
  return { placed, unplaced };
}

/** Fill strength of a governorate, 0 (no lot) to 1 (the most lots): a share of the busiest one, rounded to 0.01. */
export function lotShare(lots: number, maxLots: number): number {
  if (lots <= 0 || maxLots <= 0) return 0;
  return Math.round((lots / maxLots) * 100) / 100;
}
