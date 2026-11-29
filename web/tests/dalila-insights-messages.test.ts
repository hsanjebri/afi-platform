import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import { AREA_BANDS } from "@/lib/dalila-insights";

type Tree = { [key: string]: string | Tree };

function paths(tree: Tree, prefix = ""): string[] {
  return Object.entries(tree).flatMap(([key, value]) =>
    typeof value === "string" ? [`${prefix}${key}`] : paths(value, `${prefix}${key}.`),
  );
}

const NAMESPACES = ["dalilaNav", "dalilaInsights"] as const;

describe("dalila insights messages", () => {
  it.each(NAMESPACES)("fr_and_ar_have_same_keys (%s)", (namespace) => {
    const frKeys = paths((fr as Tree)[namespace] as Tree).sort();
    const arKeys = paths((ar as Tree)[namespace] as Tree).sort();
    expect(frKeys.length).toBeGreaterThan(0);
    expect(arKeys).toEqual(frKeys);
  });

  it("has_a_label_for_every_area_band_in_both_languages", () => {
    for (const catalogue of [fr, ar] as Tree[]) {
      const bands = ((catalogue.dalilaInsights as Tree).bands as Tree);
      expect(Object.keys(bands).sort()).toEqual([...AREA_BANDS].sort());
    }
  });

  it("has_no_empty_text", () => {
    for (const catalogue of [fr, ar] as Tree[]) {
      for (const namespace of NAMESPACES) {
        const tree = catalogue[namespace] as Tree;
        for (const key of paths(tree)) {
          const value = key.split(".").reduce<string | Tree>((node, part) => (node as Tree)[part]!, tree);
          expect((value as string).trim(), key).not.toBe("");
        }
      }
    }
  });
});
