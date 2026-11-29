import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import de from "@/messages/de.json";
import en from "@/messages/en.json";
import fr from "@/messages/fr.json";
import tr from "@/messages/tr.json";
import { PARTIAL_NAMESPACES, mergeMessages, type Messages } from "@/i18n/messages";

function leaves(tree: Messages, prefix = ""): Map<string, string> {
  const out = new Map<string, string>();
  for (const [key, value] of Object.entries(tree)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (typeof value === "string") out.set(path, value);
    else for (const [k, v] of leaves(value, path)) out.set(k, v);
  }
  return out;
}

/** Top-level `{...}` bodies of a string, braces balanced. */
function braceBodies(text: string): string[] {
  const bodies: string[] = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < text.length; i += 1) {
    if (text[i] === "{") {
      if (depth === 0) start = i + 1;
      depth += 1;
    } else if (text[i] === "}") {
      depth -= 1;
      if (depth === 0) bodies.push(text.slice(start, i));
    }
  }
  return bodies;
}

/** Argument names of an ICU message, including those inside plural/select branches. */
function argumentNames(message: string): string[] {
  const names = new Set<string>();
  for (const body of braceBodies(message)) {
    const comma = body.indexOf(",");
    names.add((comma === -1 ? body : body.slice(0, comma)).trim());
    if (comma === -1) continue;
    const second = body.indexOf(",", comma + 1);
    if (second === -1) continue;
    for (const branch of braceBodies(body.slice(second + 1))) {
      for (const inner of argumentNames(branch)) names.add(inner);
    }
  }
  return [...names].sort();
}

function partial(tree: Messages): Messages {
  const out: Messages = {};
  for (const ns of PARTIAL_NAMESPACES) if (tree[ns] !== undefined) out[ns] = tree[ns];
  return out;
}

const FR = fr as Messages;
const frLeaves = leaves(partial(FR));
const frMap = leaves((FR.dalila as Messages).map as Messages);

const FR_MAP_KEYS = [
  "title", "label", "unavailable", "zonesTitle", "zonesUnavailable", "zoneName", "showZoneLots",
  "zonesNotPlaced", "loadingLots", "zoneLotsUnavailable", "legendTitle", "legendNote", "stateCode",
  "stateOther", "stateNone", "legendCount", "legendZone", "legendRanked", "legendApproximate",
  "rankedTitle", "rankedEmpty", "rankedItem", "rankMarker", "approximate",
  "notOnMap.no_zone", "notOnMap.zone_unavailable", "notOnMap.not_in_zone", "notOnMap.no_position",
  "notOnMap.loading",
  "footprintStatus.ok", "footprintStatus.invalid", "footprintStatus.missing",
  "footprintStatus.unparsable", "footprintStatus.out_of_range",
  "notDrawnTitle", "dataTitle",
  "columns.zone", "columns.lot", "columns.state", "columns.footprint", "columns.rank",
  "notRanked",
  "controls.zoomIn", "controls.zoomOut", "controls.resetBearing", "controls.toggleAttribution",
];

describe("argumentNames", () => {
  it("reads plain, plural and select arguments", () => {
    expect(argumentNames("Bonjour {name}")).toEqual(["name"]);
    expect(argumentNames("{count, plural, one {# lot de {zone}} other {# lots}}")).toEqual(["count", "zone"]);
    expect(argumentNames("{g, select, f {{a}} other {{b}}}")).toEqual(["a", "b", "g"]);
    expect(argumentNames("sans argument")).toEqual([]);
  });
});

describe.each([
  ["en", en],
  ["de", de],
  ["tr", tr],
] as const)("%s catalogue", (locale, raw) => {
  const messages = raw as Messages;
  const own = leaves(messages);

  it(`test_${locale}_has_exactly_the_partial_namespaces`, () => {
    expect(Object.keys(messages).sort()).toEqual([...PARTIAL_NAMESPACES].sort());
  });

  it(`test_${locale}_covers_every_french_key`, () => {
    const missing = [...frLeaves.keys()].filter((key) => {
      const value = own.get(key);
      return typeof value !== "string" || value.trim() === "";
    });
    expect(missing).toEqual([]);
  });

  it(`test_${locale}_has_no_unknown_key`, () => {
    expect([...own.keys()].filter((key) => !frLeaves.has(key))).toEqual([]);
  });

  it(`test_${locale}_keeps_placeholders`, () => {
    const drift = [...frLeaves].filter(
      ([key, text]) => JSON.stringify(argumentNames(own.get(key) ?? "")) !== JSON.stringify(argumentNames(text)),
    );
    expect(drift.map(([key]) => key)).toEqual([]);
  });

  it(`test_${locale}_merged_catalogue_has_every_french_key`, () => {
    const merged = leaves(mergeMessages(FR, messages));
    const missing = [...frLeaves.keys()].filter((key) => typeof merged.get(key) !== "string" || merged.get(key) === "");
    expect(missing).toEqual([]);
  });
});

describe("dalila.map", () => {
  it("test_ar_map_keeps_placeholders", () => {
    const arMap = leaves(((ar as Messages).dalila as Messages).map as Messages);
    expect([...arMap.keys()].sort()).toEqual([...frMap.keys()].sort());
    const drift = [...frMap]
      .filter(([key, text]) => JSON.stringify(argumentNames(arMap.get(key) ?? "")) !== JSON.stringify(argumentNames(text)))
      .map(([key]) => key);
    expect(drift).toEqual([]);
  });

  it("test_fr_map_matches_spec_keys", () => {
    expect([...frMap.keys()].sort()).toEqual([...FR_MAP_KEYS].sort());
  });
});
