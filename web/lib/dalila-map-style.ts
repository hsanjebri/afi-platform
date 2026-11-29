import type { BasemapConfig, Bounds, StyleClass } from "@/lib/dalila-map-types";

export const STATE_STYLES: Record<StyleClass, { colour: string; dash: number[] | null }> = {
  c0: { colour: "#17598b", dash: null },
  c1: { colour: "#ce651b", dash: [4, 2] },
  c2: { colour: "#008d36", dash: [1, 1.5] },
  c3: { colour: "#2c89aa", dash: [6, 2, 1, 2] },
  c4: { colour: "#6b4f2a", dash: [3, 1, 1, 1] },
  other: { colour: "#5f6b7a", dash: [1, 3] },
  none: { colour: "#9aa5b1", dash: [0.5, 2] },
};

export const FILL_OPACITY = 0.35;
export const LINE_WIDTH = 2;
export const RANKED_COLOUR = "#0f4268";
export const RANKED_WIDTH = 4;
export const ZONE_FILL = "#04b4e3";
export const ZONE_STROKE = "#0f4268";
export const ZONE_RADIUS = 7;
export const ZONE_RADIUS_SELECTED = 9;
export const BACKGROUND_COLOUR = "#eef2f6";
export const TUNISIA_BOUNDS: Bounds = [[7.4, 30.1], [11.7, 37.6]];

export const SOURCE_ZONES = "dalila-zones";
export const SOURCE_LOTS = "dalila-lots";
export const SOURCE_BASEMAP = "dalila-basemap";
export const LAYER_BACKGROUND = "dalila-background";
export const LAYER_BASEMAP = "dalila-basemap";
export const LAYER_ZONES_CIRCLE = "dalila-zones-circle";
export const LAYER_LOTS_FILL = "dalila-lots-fill";
export const LAYER_LOTS_RANKED = "dalila-lots-ranked";
export const layerLotsLine = (styleClass: StyleClass): string => `dalila-lots-line-${styleClass}`;

export interface MapStyle {
  version: 8;
  sources: Record<string, unknown>;
  layers: Array<Record<string, unknown>>;
}

/** The base style: a background only, or a background under an opt-in raster basemap. Never glyphs or sprite. */
export function buildStyle(basemap: BasemapConfig | null): MapStyle {
  const layers: Array<Record<string, unknown>> = [
    { id: LAYER_BACKGROUND, type: "background", paint: { "background-color": BACKGROUND_COLOUR } },
  ];
  const sources: Record<string, unknown> = {};
  if (basemap) {
    sources[SOURCE_BASEMAP] = {
      type: "raster",
      tiles: [basemap.url],
      tileSize: 256,
      attribution: basemap.attribution,
    };
    layers.push({ id: LAYER_BASEMAP, type: "raster", source: SOURCE_BASEMAP });
  }
  return { version: 8, sources, layers };
}

const HTML_ESCAPES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

/** MapLibre renders attribution as HTML: keep it plain text. */
function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (c) => HTML_ESCAPES[c]);
}

/** The basemap from the environment: https URL with {z}, {x}, {y}, and an attribution of 1 to 300 characters (returned as HTML-escaped plain text). */
export function parseBasemap(env: Record<string, string | undefined>): BasemapConfig | null {
  const url = (env.DALILA_MAP_BASEMAP_URL ?? env.MAP_BASEMAP_URL ?? "").trim();
  const attribution = (env.DALILA_MAP_BASEMAP_ATTRIBUTION ?? env.MAP_BASEMAP_ATTRIBUTION ?? "").trim();
  if (!url || attribution.length < 1 || attribution.length > 300) return null;
  if (!["{z}", "{x}", "{y}"].every((p) => url.includes(p))) return null;
  let parsed: URL;
  try {
    parsed = new URL(url.replaceAll("{z}", "0").replaceAll("{x}", "0").replaceAll("{y}", "0"));
  } catch {
    return null;
  }
  if (parsed.protocol !== "https:") return null;
  return { url, attribution: escapeHtml(attribution) };
}

/** Distinct non-null codes ascending: the first five get c0..c4, the rest share `other`; null is `none`. */
export function styleClassFor(code: number | null, codesPresent: readonly (number | null)[]): StyleClass {
  if (code === null) return "none";
  const distinct = [...new Set(codesPresent.filter((c): c is number => c !== null))].sort((a, b) => a - b);
  const index = distinct.indexOf(code);
  if (index < 0 || index >= 5) return "other";
  return `c${index}` as StyleClass;
}
