import { describe, expect, it } from "vitest";
import { isZoneLots, isZoneMarkers } from "@/lib/dalila-map-types";

const marker = () => ({
  code: 3, name_fr: "Zone A", name_ar: null, centre: { lon: 10.1, lat: 36.8 },
  centre_status: "ok", has_outline: false, sources: [],
});
const lots = () => ({
  zone_code: 3,
  lots: [{
    lot_id: 7, lot_number: "L-1", state_code: 2, code_meanings: "", footprint_status: "ok", sources: [],
    footprints: [{ status: "ok", geometry: { type: "Polygon", coordinates: [] }, sources: [] }],
  }],
  unmatched_footprints: [],
  data_version: "v1",
});

describe("isZoneMarkers", () => {
  it("test_valid_zone_markers_accepted", () => {
    expect(isZoneMarkers({ zones: [marker()], data_version: "v1" })).toBe(true);
    expect(isZoneMarkers({ zones: [] })).toBe(true);
  });
  it("test_zone_marker_with_null_centre_accepted", () => {
    expect(isZoneMarkers({ zones: [{ ...marker(), centre: null, centre_status: "missing" }] })).toBe(true);
  });
  it("test_wrong_status_rejected", () => {
    expect(isZoneMarkers({ zones: [{ ...marker(), centre_status: "bogus" }] })).toBe(false);
    const bad = lots();
    bad.lots[0].footprint_status = "out_of_range";
    expect(isZoneLots(bad)).toBe(false);
  });
  it("test_non_integer_code_rejected", () => {
    expect(isZoneMarkers({ zones: [{ ...marker(), code: 1.5 }] })).toBe(false);
    expect(isZoneMarkers({ zones: [{ ...marker(), code: "3" }] })).toBe(false);
    expect(isZoneLots({ ...lots(), zone_code: 2.5 })).toBe(false);
    const bad = lots();
    bad.lots[0].lot_id = 1.2;
    expect(isZoneLots(bad)).toBe(false);
  });
  it("rejects a bad centre, flag or name", () => {
    expect(isZoneMarkers({ zones: [{ ...marker(), centre: { lon: "1", lat: 2 } }] })).toBe(false);
    expect(isZoneMarkers({ zones: [{ ...marker(), has_outline: "yes" }] })).toBe(false);
    expect(isZoneMarkers({ zones: [{ ...marker(), name_fr: 4 }] })).toBe(false);
    expect(isZoneMarkers({ zones: "x" })).toBe(false);
  });
  it("test_extra_fields_allowed", () => {
    expect(isZoneMarkers({ zones: [{ ...marker(), future: 1 }], more: true })).toBe(true);
    expect(isZoneLots({ ...lots(), future: 1 })).toBe(true);
  });
  it("test_non_object_rejected", () => {
    for (const v of [null, [], "x", 3, undefined]) {
      expect(isZoneMarkers(v)).toBe(false);
      expect(isZoneLots(v)).toBe(false);
    }
  });
});

describe("isZoneLots", () => {
  it("test_valid_zone_lots_accepted", () => {
    expect(isZoneLots(lots())).toBe(true);
  });
  it("test_lot_without_footprints_accepted", () => {
    const v = lots();
    v.lots[0].footprints = [];
    v.lots[0].footprint_status = "missing";
    v.lots[0].state_code = null as unknown as number;
    v.lots[0].lot_number = null as unknown as string;
    expect(isZoneLots(v)).toBe(true);
  });
  it("rejects a malformed footprint or missing arrays", () => {
    const v = lots();
    v.lots[0].footprints = [{ status: "nope", geometry: null, sources: [] }] as never;
    expect(isZoneLots(v)).toBe(false);
    expect(isZoneLots({ ...lots(), unmatched_footprints: undefined })).toBe(false);
    expect(isZoneLots({ ...lots(), lots: {} })).toBe(false);
    const g = lots();
    g.lots[0].footprints = [{ status: "ok", geometry: "x", sources: [] }] as never;
    expect(isZoneLots(g)).toBe(false);
  });
});
