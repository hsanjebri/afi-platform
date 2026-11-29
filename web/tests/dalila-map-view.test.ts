import { describe, expect, it } from "vitest";

import { boundsOf, buildMapView, drawable, zoneName, type MapViewInput } from "@/lib/dalila-map-view";
import type {
  LotOnMap,
  MapShape,
  RankedLot,
  ZoneLots,
  ZoneLotsState,
  ZoneMarker,
} from "@/lib/dalila-map-types";

const ring = (lon: number, lat: number, d = 0.01): number[][] => [
  [lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat],
];
const shape = (lon: number, lat: number, d = 0.01): MapShape => ({
  status: "ok",
  geometry: { type: "Polygon", coordinates: [ring(lon, lat, d)] },
  sources: [],
});
const lot = (id: number, footprints: MapShape[], state: number | null = 1): LotOnMap => ({
  lot_id: id,
  lot_number: `L${id}`,
  state_code: state,
  code_meanings: "",
  footprint_status: footprints.length ? footprints[0].status : "missing",
  footprints,
  sources: [],
});
const zone = (code: number, centre: { lon: number; lat: number } | null = { lon: 10, lat: 36 }): ZoneMarker => ({
  code,
  name_fr: `Zone fr ${code}`,
  name_ar: `Zone ar ${code}`,
  centre,
  centre_status: centre ? "ok" : "missing",
  has_outline: false,
  sources: [],
});
const lots = (code: number, list: LotOnMap[], unmatched: MapShape[] = []): ZoneLotsState => ({
  ok: true,
  data: { zone_code: code, lots: list, unmatched_footprints: unmatched, data_version: null } as ZoneLots,
});
const ranked = (rank: number, lotId: number, zoneCode: number | null, score = "1"): RankedLot => ({
  rank, lot_id: lotId, zone_code: zoneCode, zone_name_fr: null, zone_name_ar: null, area: null, score, max_score: "10",
});
const view = (p: Partial<MapViewInput> = {}) =>
  buildMapView({ zones: [zone(1)], zoneLots: new Map(), ranked: [], selectedZone: null, locale: "fr", ...p });

describe("buildMapView ranked pins", () => {
  it("test_three_ranked_lots_give_three_exact_pins", () => {
    const v = view({
      zoneLots: new Map([[1, lots(1, [lot(1, [shape(10, 36)]), lot(2, [shape(10.1, 36.1)]), lot(3, [shape(10.2, 36.2)])])]]),
      ranked: [ranked(1, 1, 1), ranked(2, 2, 1), ranked(3, 3, 1)],
    });
    expect(v.pins).toHaveLength(3);
    expect(v.pins.every((p) => !p.approximate)).toBe(true);
    expect(v.pins[0].position.lon).toBeCloseTo(10.005, 9);
    expect(v.pins[0].position.lat).toBeCloseTo(36.005, 9);
    expect(v.hasApproximate).toBe(false);
  });

  it("test_pins_use_api_rank_not_score", () => {
    const v = view({
      zoneLots: new Map([[1, lots(1, [lot(1, [shape(10, 36)]), lot(2, [shape(10.1, 36)]), lot(3, [shape(10.2, 36)])])]]),
      ranked: [ranked(1, 3, 1, "2"), ranked(2, 1, 1, "9"), ranked(3, 2, 1, "4")],
    });
    expect(v.ranked.map((r) => [r.rank, r.lot_id])).toEqual([[1, 3], [2, 1], [3, 2]]);
    expect(v.pins.map((p) => [p.rank, p.lot_id])).toEqual([[1, 3], [2, 1], [3, 2]]);
  });

  it("test_every_ranked_lot_has_one_row", () => {
    const zl = new Map<number, ZoneLotsState>([
      [1, lots(1, [lot(10, [shape(10, 36)]), lot(11, [])])],
      [2, { ok: false, reason: "unavailable" }],
      [3, lots(3, [])],
      [4, { ok: null }],
      [5, lots(5, [lot(50, [])])],
    ]);
    const v = view({
      zones: [zone(1), zone(2), zone(3), zone(4), zone(5, null)],
      zoneLots: zl,
      ranked: [
        ranked(1, 10, 1), ranked(2, 11, 1), ranked(3, 20, null), ranked(4, 21, 2),
        ranked(5, 22, 3), ranked(6, 23, 4), ranked(7, 50, 5), ranked(8, 24, 9),
      ],
    });
    expect(v.ranked).toHaveLength(8);
    expect(v.ranked.map((r) => [r.placed, r.approximate, r.reason])).toEqual([
      [true, false, null],
      [true, true, null],
      [false, false, "no_zone"],
      [false, false, "zone_unavailable"],
      [false, false, "not_in_zone"],
      [false, false, "loading"],
      [false, false, "no_position"],
      [false, false, "loading"],
    ]);
    expect(v.pins).toHaveLength(2);
  });

  it("test_null_zone_code_is_no_zone", () => {
    const v = view({ ranked: [ranked(1, 5, null)] });
    expect(v.ranked[0]).toMatchObject({ placed: false, reason: "no_zone", zone_code: null });
  });

  it("test_failed_zone_is_zone_unavailable", () => {
    for (const reason of ["unavailable", "not_found", "invalid"] as const) {
      const v = view({ zoneLots: new Map([[1, { ok: false, reason }]]), ranked: [ranked(1, 5, 1)] });
      expect(v.ranked[0].reason).toBe("zone_unavailable");
      expect(v.pins).toHaveLength(0);
    }
  });

  it("test_loading_zone_is_loading", () => {
    const v = view({ zoneLots: new Map([[1, { ok: null }]]), ranked: [ranked(1, 5, 1)] });
    expect(v.ranked[0].reason).toBe("loading");
  });

  it("test_lot_missing_from_zone_is_not_in_zone", () => {
    const v = view({ zoneLots: new Map([[1, lots(1, [lot(1, [shape(10, 36)])])]]), ranked: [ranked(1, 99, 1)] });
    expect(v.ranked[0]).toMatchObject({ placed: false, reason: "not_in_zone" });
  });

  it("test_no_footprint_falls_back_to_zone_centre_approximate", () => {
    const v = view({ zoneLots: new Map([[1, lots(1, [lot(1, [])])]]), ranked: [ranked(1, 1, 1)] });
    expect(v.pins).toHaveLength(1);
    expect(v.pins[0]).toMatchObject({ approximate: true, position: { lon: 10, lat: 36 } });
    expect(v.ranked[0]).toMatchObject({ placed: true, approximate: true, reason: null });
    expect(v.hasApproximate).toBe(true);
  });

  it("test_no_footprint_no_centre_is_no_position", () => {
    const v = view({ zones: [zone(1, null)], zoneLots: new Map([[1, lots(1, [lot(1, [])])]]), ranked: [ranked(1, 1, 1)] });
    expect(v.ranked[0]).toMatchObject({ placed: false, reason: "no_position" });
    expect(v.pins).toHaveLength(0);
  });

  it("test_lot_with_two_footprints_draws_both_pins_first", () => {
    const v = view({
      zoneLots: new Map([[1, lots(1, [lot(1, [shape(10, 36), shape(10.5, 36.5)])])]]),
      ranked: [ranked(1, 1, 1)],
    });
    expect(v.lots.features).toHaveLength(2);
    expect(v.pins).toHaveLength(1);
    expect(v.pins[0].position.lon).toBeCloseTo(10.005, 9);
    expect(v.lots.features.every((f) => f.properties.rank === 1)).toBe(true);
  });

  it("test_unmatched_footprints_not_drawn", () => {
    const v = view({ zoneLots: new Map([[1, lots(1, [lot(1, [shape(10, 36)])], [shape(10.4, 36.4)])]]) });
    expect(v.lots.features).toHaveLength(1);
  });
});

describe("drawable and coordinate range", () => {
  it("test_out_of_range_coordinates_not_drawn", () => {
    for (const bad of [181, NaN, Infinity]) {
      const s: MapShape = { status: "ok", geometry: { type: "Polygon", coordinates: [[[bad, 36], [10, 36], [10, 37], [bad, 36]]] }, sources: [] };
      expect(drawable(s)).toBe("out_of_range");
    }
    const v = view({
      zoneLots: new Map([[1, lots(1, [lot(1, [{ status: "ok", geometry: { type: "Polygon", coordinates: [[[181, 36], [10, 36], [10, 37], [181, 36]]] }, sources: [] }])])]]),
    });
    expect(v.lots.features).toHaveLength(0);
    expect(v.lotRows[0].status).toBe("out_of_range");
  });

  it("test_mercator_latitude_limit", () => {
    const at = (lat: number): MapShape => ({ status: "ok", geometry: { type: "Polygon", coordinates: [[[10, lat], [10.1, lat], [10.1, lat], [10, lat]]] }, sources: [] });
    expect(drawable(at(85.0511))).toBe("ok");
    expect(drawable(at(-85.0511))).toBe("ok");
    expect(drawable(at(85.0512))).toBe("out_of_range");
    expect(drawable(at(-85.0512))).toBe("out_of_range");
    expect(drawable(at(-90))).toBe("out_of_range");
    expect(boundsOf([at(85.0512).geometry!, shape(10, 36).geometry!], [])).toEqual([[10, 36], [10.01, 36.01]]);
    expect(boundsOf([], [{ lon: 10, lat: -85.0512 }])).toBeNull();
    const v = view({ zones: [zone(1, { lon: 10, lat: 85.0512 }), zone(2)] });
    expect(v.zones.features.map((f) => f.properties.code)).toEqual([2]);
    expect(v.zonesNotPlaced).toBe(1);
    expect(v.zoneRows.map((r) => r.placed)).toEqual([false, true]);
  });

  it("test_malformed_ok_geometry_is_invalid", () => {
    const bad: MapShape[] = [
      { status: "ok", geometry: null, sources: [] },
      { status: "ok", geometry: { type: "Point", coordinates: [10, 36] }, sources: [] },
      { status: "ok", geometry: { type: "Polygon" }, sources: [] },
      { status: "ok", geometry: { type: "Polygon", coordinates: [] }, sources: [] },
      { status: "ok", geometry: { type: "Polygon", coordinates: [[[10, 36], [10, 37]]] }, sources: [] },
      { status: "ok", geometry: { type: "Polygon", coordinates: [[["a", 36], [1, 1], [2, 2], [3, 3]]] }, sources: [] },
      { status: "ok", geometry: { type: "MultiPolygon", coordinates: [[]] }, sources: [] },
    ];
    for (const s of bad) expect(drawable(s)).toBe("invalid");
    expect(drawable({ status: "missing", geometry: null, sources: [] })).toBe("missing");
    expect(drawable({ status: "unparsable", geometry: null, sources: [] })).toBe("unparsable");
    expect(drawable({ status: "invalid", geometry: shape(10, 36).geometry, sources: [] })).toBe("invalid");
    expect(drawable({ status: "ok", geometry: { type: "MultiPolygon", coordinates: [[ring(10, 36)], [ring(11, 36)]] }, sources: [] })).toBe("ok");
  });
});

describe("fan-out of coincident pins", () => {
  const noFootprint = new Map<number, ZoneLotsState>([[1, lots(1, [lot(1, []), lot(2, []), lot(3, [])])]]);

  it("test_coincident_pins_fan_out_in_rank_order", () => {
    const ltr = view({ zoneLots: noFootprint, ranked: [ranked(1, 1, 1), ranked(2, 2, 1), ranked(3, 3, 1)] });
    expect(ltr.pins.map((p) => p.approximate)).toEqual([true, true, true]);
    expect(ltr.pins.map((p) => p.offset)).toEqual([[-40, -26], [0, -26], [40, -26]]);
    const rtl = view({ zoneLots: noFootprint, ranked: [ranked(1, 1, 1), ranked(2, 2, 1), ranked(3, 3, 1)], locale: "ar" });
    expect(rtl.pins.map((p) => p.offset)).toEqual([[40, -26], [0, -26], [-40, -26]]);
    // delivered out of order: offsets still follow rank
    const shuffled = view({ zoneLots: noFootprint, ranked: [ranked(3, 3, 1), ranked(1, 1, 1), ranked(2, 2, 1)] });
    expect(shuffled.pins.map((p) => [p.rank, p.offset[0]])).toEqual([[3, 40], [1, -40], [2, 0]]);
    // a lone pin
    const lone = view({ zoneLots: noFootprint, ranked: [ranked(1, 1, 1)] });
    expect(lone.pins[0].offset).toEqual([0, -26]);
    const loneRtl = view({ zoneLots: noFootprint, ranked: [ranked(1, 1, 1)], locale: "ar" });
    expect(Object.is(loneRtl.pins[0].offset[0], -0)).toBe(false);
    // two exact pins sharing a footprint centre
    const exact = view({
      zoneLots: new Map([[1, lots(1, [lot(1, [shape(10, 36)]), lot(2, [shape(10, 36)]), lot(3, [shape(11, 36)])])]]),
      ranked: [ranked(1, 1, 1), ranked(2, 2, 1), ranked(3, 3, 1)],
    });
    expect(exact.pins.map((p) => p.offset)).toEqual([[-20, 0], [20, 0], [0, 0]]);
  });

  it("test_approximate_pins_are_lifted_exact_pins_are_not", () => {
    const mixed = view({
      zoneLots: new Map([[1, lots(1, [lot(1, [shape(10, 36)]), lot(2, []), lot(3, [])])]]),
      ranked: [ranked(1, 1, 1), ranked(2, 2, 1), ranked(3, 3, 1)],
    });
    const byLot = new Map(mixed.pins.map((p) => [p.lot_id, p]));
    expect(byLot.get(1)!.approximate).toBe(false);
    expect(byLot.get(1)!.offset[1]).toBe(0);
    expect(byLot.get(2)!.offset[1]).toBe(-26);
    expect(byLot.get(3)!.offset[1]).toBe(-26);
  });

  it("test_rtl_mirrors_x_only_not_the_lift", () => {
    const input = { zoneLots: noFootprint, ranked: [ranked(1, 1, 1), ranked(2, 2, 1)] };
    const ltr = view(input).pins.map((p) => p.offset);
    const rtl = view({ ...input, locale: "ar" }).pins.map((p) => p.offset);
    expect(rtl.map((o) => o[0])).toEqual(ltr.map((o) => -o[0]));
    expect(rtl.map((o) => o[1])).toEqual(ltr.map((o) => o[1]));
    expect(rtl.map((o) => o[1])).toEqual([-26, -26]);
  });
});

describe("fit", () => {
  it("test_fit_bounds_cover_ranked_lots", () => {
    const v = view({
      zoneLots: new Map([[1, lots(1, [lot(1, [shape(10, 36)]), lot(2, [shape(11, 37)]), lot(3, [])])]]),
      ranked: [ranked(1, 1, 1), ranked(2, 2, 1), ranked(3, 3, 1)],
    });
    expect(v.fitBounds).toEqual([[10, 36], [11.01, 37.01]]);
  });

  it("test_fit_single_point_gives_degenerate_bounds", () => {
    const v = view({ zoneLots: new Map([[1, lots(1, [lot(1, [])])]]), ranked: [ranked(1, 1, 1)] });
    expect(v.fitBounds).toEqual([[10, 36], [10, 36]]);
  });

  it("test_fit_falls_back_to_zone_then_zones_then_null", () => {
    const zones = [zone(1, { lon: 9, lat: 35 }), zone(2, { lon: 11, lat: 37 })];
    const zl = new Map([[1, lots(1, [lot(1, [shape(10, 36)])])]]);
    expect(view({ zones, zoneLots: zl, selectedZone: 1 }).fitBounds).toEqual([[10, 36], [10.01, 36.01]]);
    // picked zone with nothing drawable: zone centres
    expect(view({ zones, zoneLots: new Map(), selectedZone: 2 }).fitBounds).toEqual([[9, 35], [11, 37]]);
    expect(view({ zones }).fitBounds).toEqual([[9, 35], [11, 37]]);
    expect(view({ zones: null }).fitBounds).toBeNull();
    expect(view({ zones: [zone(1, null)] }).fitBounds).toBeNull();
  });

  it("test_fit_key_changes_only_with_placement", () => {
    const zl = new Map([[1, lots(1, [lot(1, [shape(10, 36)]), lot(2, [])])]]);
    const a = view({ zoneLots: zl, ranked: [ranked(1, 1, 1, "3"), ranked(2, 2, 1, "2")] });
    const b = view({ zoneLots: zl, ranked: [ranked(1, 1, 1, "9"), ranked(2, 2, 1, "1")] });
    expect(a.fitKey).toBe("ranked:1,2~");
    expect(b.fitKey).toBe(a.fitKey);
    const c = view({ zoneLots: zl, ranked: [ranked(1, 2, 1), ranked(2, 1, 1)] });
    expect(c.fitKey).toBe("ranked:2~,1");
    expect(view({ zoneLots: zl, selectedZone: 1 }).fitKey).toBe("zone:1:1");
    expect(view({ zoneLots: new Map(), selectedZone: 1 }).fitKey).toBe("zone:1:0");
    expect(view({ zones: [zone(1), zone(2), zone(3, null)] }).fitKey).toBe("zones:2");
    expect(view({ zones: null }).fitKey).toBe("default");
  });
});

describe("names, zones and legend", () => {
  it("test_zone_name_by_locale_with_fallback", () => {
    const z = zone(1);
    expect(zoneName(z, "ar")).toBe("Zone ar 1");
    expect(zoneName(z, "fr")).toBe("Zone fr 1");
    expect(zoneName(z, "en")).toBe("Zone fr 1");
    expect(zoneName({ ...z, name_ar: null }, "ar")).toBe("Zone fr 1");
    expect(zoneName({ ...z, name_fr: null }, "fr")).toBe("Zone ar 1");
    expect(zoneName({ ...z, name_fr: null, name_ar: null }, "ar")).toBeNull();
    expect(zoneName(undefined, "fr")).toBeNull();
  });

  it("test_zones_null_gives_no_zone_features", () => {
    const v = view({ zones: null });
    expect(v.zones.features).toEqual([]);
    expect(v.zoneRows).toEqual([]);
    expect(v.zonesNotPlaced).toBe(0);
  });

  it("test_legend_counts_by_class", () => {
    const zl = new Map([[1, lots(1, [
      lot(1, [shape(10, 36)], 7), lot(2, [shape(10, 36)], 7), lot(3, [], 3), lot(4, [], null),
      lot(5, [], 20), lot(6, [], 21), lot(7, [], 22), lot(8, [], 23),
    ])]]);
    const v = view({ zoneLots: zl });
    expect(v.legend).toEqual([
      { styleClass: "c0", code: 3, count: 1 },
      { styleClass: "c1", code: 7, count: 2 },
      { styleClass: "c2", code: 20, count: 1 },
      { styleClass: "c3", code: 21, count: 1 },
      { styleClass: "c4", code: 22, count: 1 },
      { styleClass: "other", code: null, count: 1 },
      { styleClass: "none", code: null, count: 1 },
    ]);
    expect(v.lotRows).toHaveLength(8);
    expect(v.lotRows.map((r) => r.lot_id)).toEqual([1, 2, 3, 4, 5, 6, 7, 8]);
    expect(v.lotRows[2].status).toBe("missing");
    expect(v.lotRows[0]).toMatchObject({ status: "ok", rank: null, zone_name: "Zone fr 1" });
  });

  it("test_empty_inputs_give_empty_view", () => {
    const v = buildMapView({ zones: [], zoneLots: new Map(), ranked: [], selectedZone: null, locale: "fr" });
    expect(v).toEqual({
      zones: { type: "FeatureCollection", features: [] },
      lots: { type: "FeatureCollection", features: [] },
      pins: [], ranked: [], lotRows: [], zoneRows: [], legend: [],
      zonesNotPlaced: 0, hasApproximate: false, fitBounds: null, fitKey: "default",
    });
  });
});

describe("buildMapView API ranks", () => {
  const zl = new Map([[1, lots(1, [lot(1, [shape(10, 36)]), lot(2, [shape(10.1, 36)]), lot(3, [shape(10.2, 36)])])]]);

  it("test_ranks_out_of_order_are_kept_as_given", () => {
    const v = view({ zoneLots: zl, ranked: [ranked(3, 1, 1), ranked(1, 2, 1), ranked(2, 3, 1)] });
    expect(v.ranked.map((r) => [r.rank, r.lot_id])).toEqual([[3, 1], [1, 2], [2, 3]]);
    expect(v.pins.map((p) => [p.rank, p.lot_id])).toEqual([[3, 1], [1, 2], [2, 3]]);
  });

  it("test_skipped_ranks_are_not_renumbered", () => {
    const v = view({ zoneLots: zl, ranked: [ranked(2, 1, 1), ranked(3, 2, 1)] });
    expect(v.ranked.map((r) => r.rank)).toEqual([2, 3]);
    expect(v.pins.map((p) => p.rank)).toEqual([2, 3]);
  });
});

describe("buildMapView coincidence tolerance", () => {
  // positions are bucketed at 1e-7 degrees: 10 - 2e-8 and 10 + 3e-8 share a bucket, 10 and 10 + 1e-6 do not
  const pinsAt = (lons: number[]) =>
    view({
      zoneLots: new Map([[1, lots(1, lons.map((lon, i) => lot(i + 1, [shape(lon - 0.005, 36 - 0.005)])))]]),
      ranked: lons.map((_, i) => ranked(i + 1, i + 1, 1)),
    }).pins;

  it("test_pins_5e8_degrees_apart_fan_out", () => {
    const pins = pinsAt([10 - 2e-8, 10 + 3e-8]);
    expect(pins.map((p) => p.offset[0])).not.toEqual([0, 0]);
    expect(pins[0].offset[0]).not.toBe(pins[1].offset[0]);
  });

  it("test_pins_1e6_degrees_apart_do_not_fan_out", () => {
    const pins = pinsAt([10, 10 + 1e-6]);
    expect(pins.map((p) => p.offset)).toEqual([[0, 0], [0, 0]]);
  });
});
