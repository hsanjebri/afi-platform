import type { RankedLot } from "@/lib/dalila-conversation";

export type GeometryStatus = "ok" | "invalid" | "missing" | "unparsable";
export const GEOMETRY_STATUSES: readonly GeometryStatus[] = ["ok", "invalid", "missing", "unparsable"];
export interface GeoPoint { lon: number; lat: number }
/** A GeoJSON geometry as the API serves it; only Polygon and MultiPolygon footprints are drawn. */
export interface ApiGeometry { type: string; coordinates?: unknown }
export interface MapShape { status: GeometryStatus; geometry: ApiGeometry | null; sources: unknown[] }
export interface ZoneMarker {
  code: number; name_fr: string | null; name_ar: string | null;
  centre: GeoPoint | null; centre_status: GeometryStatus; has_outline: boolean; sources: unknown[];
}
export interface ZoneMarkers { zones: ZoneMarker[]; data_version: unknown }
export interface LotOnMap {
  lot_id: number; lot_number: string | null; state_code: number | null; code_meanings: string;
  footprint_status: GeometryStatus; footprints: MapShape[]; sources: unknown[];
}
export interface ZoneLots { zone_code: number; lots: LotOnMap[]; unmatched_footprints: MapShape[]; data_version: unknown }

export type ZoneLotsResult = { ok: true; data: ZoneLots } | { ok: false; reason: "unavailable" | "not_found" | "invalid" };
/** `{ ok: null }` while loading. */
export type ZoneLotsState = ZoneLotsResult | { ok: null };

export type StyleClass = "c0" | "c1" | "c2" | "c3" | "c4" | "other" | "none";
export const STYLE_CLASSES: readonly StyleClass[] = ["c0", "c1", "c2", "c3", "c4", "other", "none"];
export type DrawStatus = GeometryStatus | "out_of_range";
export type NotOnMapReason = "no_zone" | "zone_unavailable" | "not_in_zone" | "no_position" | "loading";
/** [[west, south], [east, north]] */
export type Bounds = [[number, number], [number, number]];

export interface Feature<G, P> { type: "Feature"; geometry: G; properties: P }
export interface FeatureCollection<G, P> { type: "FeatureCollection"; features: Feature<G, P>[] }
export interface PointGeometry { type: "Point"; coordinates: [number, number] }
export interface AreaGeometry { type: "Polygon" | "MultiPolygon"; coordinates: unknown }
export interface ZoneProps { code: number; selected: boolean }
/** `rank` is 0 for a lot the conversation did not rank (MapLibre filters handle 0 better than null). */
export interface LotProps { lot_id: number; zone_code: number; styleClass: StyleClass; rank: number }

/** `offset` is the marker's pixel offset [x, y] that fans out pins sharing a position (see Approach). */
export interface RankPin {
  rank: number; lot_id: number; zone_code: number; position: GeoPoint; approximate: boolean; offset: [number, number];
}
/** Web-Mercator latitude limit: a coordinate beyond it is not drawable. */
export const MAX_MERCATOR_LAT = 85.0511;
export interface RankRow {
  rank: number; lot_id: number; zone_code: number | null; zone_name: string | null;
  placed: boolean; approximate: boolean; reason: NotOnMapReason | null;
}
export interface LotRow {
  lot_id: number; lot_number: string | null; zone_code: number; zone_name: string | null;
  state_code: number | null; styleClass: StyleClass; status: DrawStatus; rank: number | null;
}
export interface LegendEntry { styleClass: StyleClass; code: number | null; count: number }
export interface ZoneRow { code: number; name: string | null; placed: boolean; lots: ZoneLotsState | null }

export interface MapView {
  zones: FeatureCollection<PointGeometry, ZoneProps>;
  lots: FeatureCollection<AreaGeometry, LotProps>;
  pins: RankPin[];
  ranked: RankRow[];
  lotRows: LotRow[];
  zoneRows: ZoneRow[];
  legend: LegendEntry[];
  zonesNotPlaced: number;
  hasApproximate: boolean;
  fitBounds: Bounds | null;
  fitKey: string;
}

export interface BasemapConfig { url: string; attribution: string }

export type { RankedLot };

type Obj = Record<string, unknown>;

const isObject = (v: unknown): v is Obj => typeof v === "object" && v !== null && !Array.isArray(v);
const isInt = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v);
const isStringOrNull = (v: unknown): boolean => v === null || typeof v === "string";
const isIntOrNull = (v: unknown): boolean => v === null || isInt(v);
const isStatus = (v: unknown): boolean => GEOMETRY_STATUSES.includes(v as GeometryStatus);
const isPoint = (v: unknown): boolean =>
  isObject(v) && typeof v.lon === "number" && typeof v.lat === "number";

function isZoneMarker(v: unknown): boolean {
  return (
    isObject(v) &&
    isInt(v.code) &&
    isStringOrNull(v.name_fr) &&
    isStringOrNull(v.name_ar) &&
    (v.centre === null || isPoint(v.centre)) &&
    isStatus(v.centre_status) &&
    typeof v.has_outline === "boolean"
  );
}

function isMapShape(v: unknown): boolean {
  return isObject(v) && isStatus(v.status) && (v.geometry === null || isObject(v.geometry));
}

function isLotOnMap(v: unknown): boolean {
  return (
    isObject(v) &&
    isInt(v.lot_id) &&
    isIntOrNull(v.state_code) &&
    isStringOrNull(v.lot_number) &&
    isStatus(v.footprint_status) &&
    Array.isArray(v.footprints) &&
    v.footprints.every(isMapShape)
  );
}

export function isZoneMarkers(value: unknown): value is ZoneMarkers {
  return isObject(value) && Array.isArray(value.zones) && value.zones.every(isZoneMarker);
}

export function isZoneLots(value: unknown): value is ZoneLots {
  return (
    isObject(value) &&
    isInt(value.zone_code) &&
    Array.isArray(value.lots) &&
    value.lots.every(isLotOnMap) &&
    Array.isArray(value.unmatched_footprints)
  );
}
