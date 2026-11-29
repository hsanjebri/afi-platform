// @vitest-environment happy-dom
import { describe, expect, it, vi } from "vitest";
import { mountMap, type MapLabels } from "@/components/dalila/map-engine";
import { STATE_STYLES, TUNISIA_BOUNDS, buildStyle } from "@/lib/dalila-map-style";
import { STYLE_CLASSES, type MapView, type RankPin } from "@/lib/dalila-map-types";
import { createFakeMaplibre } from "./fake-maplibre";

const labels: MapLabels = {
  mapLabel: "Map label",
  zoomIn: "In",
  zoomOut: "Out",
  resetBearing: "North",
  toggleAttribution: "Credits",
  rankMarker: (pin) => `rank ${pin.rank} lot ${pin.lot_id}`,
};

const pin = (rank: number, offset: [number, number] = [0, 0]): RankPin => ({
  rank, lot_id: 100 + rank, zone_code: 1, position: { lon: 10 + rank / 10, lat: 35 }, approximate: rank === 2, offset,
});

function view(over: Partial<MapView> = {}): MapView {
  return {
    zones: { type: "FeatureCollection", features: [] },
    lots: { type: "FeatureCollection", features: [] },
    pins: [], ranked: [], lotRows: [], zoneRows: [], legend: [],
    zonesNotPlaced: 0, hasApproximate: false, fitBounds: null, fitKey: "k1",
    ...over,
  };
}

function setup(dir: "ltr" | "rtl" = "ltr") {
  const fake = createFakeMaplibre();
  const container = document.createElement("div");
  const style = buildStyle(null);
  const onZoneClick = vi.fn();
  const engine = mountMap(fake.lib, container, { style, dir, labels, onZoneClick });
  return { ...fake, map: fake.maps[0], container, style, engine, onZoneClick };
}

describe("map engine", () => {
  it("test_mount_uses_given_style_and_no_remote_plugin", () => {
    const { map, style, engine, setRTLTextPlugin, addProtocol } = setup();
    map.fire("load");
    engine.render(view());
    expect(map.options.style).toEqual(style);
    expect(map.options.bounds).toEqual(TUNISIA_BOUNDS);
    expect(map.options.attributionControl).toBe(false);
    expect(setRTLTextPlugin.calls).toHaveLength(0);
    expect(addProtocol.calls).toHaveLength(0);
  });

  it("test_controls_top_right_in_ltr_top_left_in_rtl", () => {
    const ltr = setup("ltr").map.controls.map((c) => c.position);
    const rtl = setup("rtl").map.controls.map((c) => c.position);
    expect(ltr).toEqual(["top-right", "bottom-right"]);
    expect(rtl).toEqual(["top-left", "bottom-left"]);
  });

  it("test_map_is_north_up_without_compass", () => {
    const { map } = setup();
    expect(map.options.dragRotate).toBe(false);
    expect(map.options.touchPitch).toBe(false);
    expect(map.rotationDisabled).toBe(1);
    const nav = map.controls.find((c) => c.position === "top-right")!.control as { options?: { showCompass?: boolean } };
    expect(nav.options?.showCompass).toBe(false);
  });

  it("test_zoom_labels_passed_to_locale", () => {
    const { map } = setup();
    expect(map.options.locale["NavigationControl.ZoomIn"]).toBe("In");
    expect(map.options.locale["NavigationControl.ZoomOut"]).toBe("Out");
  });

  it("test_control_strings_from_labels", () => {
    const { map, container } = setup();
    expect(map.options.locale).toEqual({
      "NavigationControl.ZoomIn": "In",
      "NavigationControl.ZoomOut": "Out",
      "NavigationControl.ResetBearing": "North",
      "AttributionControl.ToggleAttribution": "Credits",
    });
    expect(container.getAttribute("aria-label")).toBe("Map label");
  });

  it("test_render_before_load_is_applied_on_load", () => {
    const { map, engine, markers } = setup();
    const zones = { type: "FeatureCollection", features: [{ type: "Feature", geometry: { type: "Point", coordinates: [10, 35] }, properties: { code: 1, selected: false } }] } as MapView["zones"];
    engine.render(view({ zones, pins: [pin(1)] }));
    expect(map.sources.size).toBe(0);
    expect(markers).toHaveLength(0);
    map.fire("load");
    expect(map.getSource("dalila-zones")?.data).toEqual(zones);
    expect(markers).toHaveLength(1);
    expect(map.fitCalls).toHaveLength(1);
  });

  it("test_render_sets_sources_and_layers_once", () => {
    const { map, engine } = setup();
    map.fire("load");
    engine.render(view());
    engine.render(view({ fitKey: "k2" }));
    expect(map.addSourceCalls).toBe(2);
    expect([...map.sources.keys()].sort()).toEqual(["dalila-lots", "dalila-zones"]);
    const ids = map.layers.map((l) => l.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids).toContain("dalila-lots-fill");
    expect(ids).toContain("dalila-lots-ranked");
    expect(ids).toContain("dalila-zones-circle");
    expect(map.layers.find((l) => l.id === "dalila-lots-ranked").filter).toEqual([">", ["get", "rank"], 0]);
    expect(map.getSource("dalila-lots")?.setDataCalls).toHaveLength(2);
    expect(map.getSource("dalila-zones")?.setDataCalls).toHaveLength(2);
  });

  it("test_three_pins_give_three_numbered_markers", () => {
    const { map, engine, markers } = setup();
    map.fire("load");
    engine.render(view({ pins: [pin(1), pin(2), pin(3)] }));
    expect(markers).toHaveLength(3);
    const els = markers.map((m) => m.options.element as HTMLElement);
    expect(els.map((e) => e.textContent)).toEqual(["1", "2", "3"]);
    expect(els.map((e) => e.getAttribute("aria-label"))).toEqual(["rank 1 lot 101", "rank 2 lot 102", "rank 3 lot 103"]);
    expect(els.map((e) => e.getAttribute("role"))).toEqual(["img", "img", "img"]);
    expect(els[1].dataset.approximate).toBe("true");
    expect(els[0].dataset.approximate).toBe("false");
    expect(els[0].dataset.lot).toBe("101");
    expect(els[0].className).toBe("dalila-rank-marker");
    expect(markers[0].lngLat).toEqual([10.1, 35]);
    expect(markers.every((m) => m.map === map)).toBe(true);
  });

  it("test_rerender_replaces_markers", () => {
    const { map, engine, markers } = setup();
    map.fire("load");
    engine.render(view({ pins: [pin(1), pin(2), pin(3)] }));
    engine.render(view({ pins: [pin(1)] }));
    expect(markers).toHaveLength(4);
    expect(markers.slice(0, 3).every((m) => m.removed)).toBe(true);
    expect(markers[3].removed).toBe(false);
  });

  it("test_marker_offsets_applied", () => {
    const { map, engine, markers } = setup();
    map.fire("load");
    engine.render(view({ pins: [pin(1, [0, 0]), pin(2, [14, -6]), pin(3, [-14, 6])] }));
    expect(markers.map((m) => m.options.offset)).toEqual([[0, 0], [14, -6], [-14, 6]]);
  });

  it("test_fit_only_when_fit_key_changes", () => {
    const { map, engine } = setup();
    map.fire("load");
    const bounds: [[number, number], [number, number]] = [[9, 34], [10, 35]];
    engine.render(view({ fitBounds: bounds, fitKey: "a" }));
    engine.render(view({ fitBounds: bounds, fitKey: "a" }));
    expect(map.fitCalls).toHaveLength(1);
    expect(map.fitCalls[0]).toEqual({ bounds, options: { padding: 48, maxZoom: 16 } });
    engine.render(view({ fitBounds: bounds, fitKey: "b" }));
    expect(map.fitCalls).toHaveLength(2);
  });

  it("test_null_bounds_fit_default_view", () => {
    const { map, engine } = setup();
    map.fire("load");
    engine.render(view({ fitBounds: null }));
    expect(map.fitCalls[0].bounds).toEqual(TUNISIA_BOUNDS);
  });

  it("test_zone_click_reports_code", () => {
    const { map, engine, onZoneClick } = setup();
    map.fire("load");
    engine.render(view());
    map.fire("click", { features: [{ properties: { code: 7 } }] }, "dalila-zones-circle");
    expect(onZoneClick).toHaveBeenCalledWith(7);
    map.fire("click", { features: [] }, "dalila-zones-circle");
    map.fire("click", { features: [{ properties: { code: 9 } }] });
    expect(onZoneClick).toHaveBeenCalledTimes(1);
  });

  it("test_destroy_removes_map_and_markers", () => {
    const { map, engine, markers } = setup();
    map.fire("load");
    engine.render(view({ pins: [pin(1), pin(2)] }));
    engine.destroy();
    expect(map.removed).toBe(true);
    expect(markers.every((m) => m.removed)).toBe(true);
    engine.render(view({ pins: [pin(1)], fitKey: "z" }));
    expect(markers).toHaveLength(2);
  });

  it("test_one_line_layer_per_style_class_with_its_dash", () => {
    const { map } = setup();
    map.fire("load");
    for (const c of STYLE_CLASSES) {
      const layers = map.layers.filter((l) => l.id === `dalila-lots-line-${c}`);
      expect(layers).toHaveLength(1);
      expect(layers[0].filter).toEqual(["==", ["get", "styleClass"], c]);
      expect(layers[0].paint["line-dasharray"]).toEqual(STATE_STYLES[c].dash ?? undefined);
      expect(layers[0].paint["line-color"]).toBe(STATE_STYLES[c].colour);
    }
  });
});
