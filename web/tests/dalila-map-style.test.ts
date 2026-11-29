import { describe, expect, it } from "vitest";
import { buildStyle, parseBasemap, STATE_STYLES, styleClassFor } from "@/lib/dalila-map-style";
import { STYLE_CLASSES } from "@/lib/dalila-map-types";

const URL_OK = "https://tiles.example.org/{z}/{x}/{y}.png";
const env = (url?: string, attribution?: string) => ({
  DALILA_MAP_BASEMAP_URL: url,
  DALILA_MAP_BASEMAP_ATTRIBUTION: attribution,
});

describe("buildStyle", () => {
  it("test_default_style_requests_nothing", () => {
    const style = buildStyle(null);
    expect(style.version).toBe(8);
    expect(Object.keys(style.sources)).toEqual([]);
    expect(style).not.toHaveProperty("glyphs");
    expect(style).not.toHaveProperty("sprite");
    expect(JSON.stringify(style)).not.toContain("http");
    expect(style.layers.map((l) => l.id)).toEqual(["dalila-background"]);
  });
  it("test_basemap_style_adds_raster_source", () => {
    const style = buildStyle({ url: URL_OK, attribution: "© Example" });
    expect(style.sources["dalila-basemap"]).toEqual({
      type: "raster", tiles: [URL_OK], tileSize: 256, attribution: "© Example",
    });
    expect(style.layers.map((l) => l.id)).toEqual(["dalila-background", "dalila-basemap"]);
    expect(style).not.toHaveProperty("glyphs");
    expect(style).not.toHaveProperty("sprite");
  });
});

describe("parseBasemap", () => {
  it("test_parse_basemap_accepts_https_template", () => {
    expect(parseBasemap(env(`  ${URL_OK} `, "  © Example "))).toEqual({ url: URL_OK, attribution: "© Example" });
    expect(parseBasemap(env(URL_OK, "x".repeat(300)))).not.toBeNull();
  });
  it("test_parse_basemap_rejects_http", () => {
    expect(parseBasemap(env("http://tiles.example.org/{z}/{x}/{y}.png", "a"))).toBeNull();
    expect(parseBasemap(env("ftp://tiles.example.org/{z}/{x}/{y}.png", "a"))).toBeNull();
    expect(parseBasemap(env("not a url {z}{x}{y}", "a"))).toBeNull();
  });
  it("test_parse_basemap_rejects_missing_placeholder", () => {
    for (const p of ["{z}", "{x}", "{y}"]) {
      expect(parseBasemap(env(URL_OK.replace(p, "1"), "a")), `without ${p}`).toBeNull();
    }
  });
  it("test_parse_basemap_escapes_attribution_markup", () => {
    for (const raw of ["<img src=x onerror=alert(1)>", "© <b>OSM</b>"]) {
      const basemap = parseBasemap(env(URL_OK, raw));
      expect(basemap).not.toBeNull();
      const style = buildStyle(basemap);
      const attribution = (style.sources["dalila-basemap"] as { attribution: string }).attribution;
      expect(attribution).not.toContain("<");
      expect(attribution).not.toContain(">");
    }
    expect(parseBasemap(env(URL_OK, "© <b>OSM</b>"))?.attribution).toBe("© &lt;b&gt;OSM&lt;/b&gt;");
    expect(parseBasemap(env(URL_OK, `a & "b" 'c'`))?.attribution).toBe("a &amp; &quot;b&quot; &#39;c&#39;");
  });
  it("test_parse_basemap_plain_attribution_unchanged", () => {
    expect(parseBasemap(env(URL_OK, "© OpenStreetMap contributors"))?.attribution).toBe("© OpenStreetMap contributors");
  });
  it("test_parse_basemap_requires_attribution", () => {
    expect(parseBasemap(env(URL_OK, undefined))).toBeNull();
    expect(parseBasemap(env(URL_OK, "   "))).toBeNull();
    expect(parseBasemap(env(URL_OK, "x".repeat(301)))).toBeNull();
  });
  it("test_parse_basemap_unset_gives_null", () => {
    expect(parseBasemap({})).toBeNull();
    expect(parseBasemap(env("", ""))).toBeNull();
    expect(parseBasemap(env(undefined, "a"))).toBeNull();
  });
});

describe("state styles", () => {
  it("test_each_state_class_has_unique_colour_and_dash", () => {
    expect(Object.keys(STATE_STYLES).sort()).toEqual([...STYLE_CLASSES].sort());
    const colours = STYLE_CLASSES.map((c) => STATE_STYLES[c].colour);
    const dashes = STYLE_CLASSES.map((c) => JSON.stringify(STATE_STYLES[c].dash));
    expect(new Set(colours).size).toBe(STYLE_CLASSES.length);
    expect(new Set(dashes).size).toBe(STYLE_CLASSES.length);
    expect(STATE_STYLES.c0.dash).toBeNull();
  });
  it("test_style_class_boundaries", () => {
    expect(styleClassFor(null, [])).toBe("none");
    expect(styleClassFor(null, [1, 2])).toBe("none");
    const five = [50, 10, 40, 20, 30];
    expect([10, 20, 30, 40, 50].map((c) => styleClassFor(c, five))).toEqual(["c0", "c1", "c2", "c3", "c4"]);
    const six = [...five, 60];
    expect(styleClassFor(50, six)).toBe("c4");
    expect(styleClassFor(60, six)).toBe("other");
    expect(styleClassFor(2, [1, 1, 1, 2, 2])).toBe("c1");
    expect(styleClassFor(2, [null, 1, 2])).toBe("c1");
    expect(styleClassFor(9, [10, 9])).toBe("c0");
    expect(styleClassFor(10, [10, 9])).toBe("c1");
    expect(styleClassFor(-5, [0, -5, 3])).toBe("c0");
    expect(styleClassFor(0, [0, -5, 3])).toBe("c1");
  });
});
