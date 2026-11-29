import type { AppLocale } from "@/i18n/routing";
import { styleClassFor } from "@/lib/dalila-map-style";
import {
  MAX_MERCATOR_LAT,
  STYLE_CLASSES,
  type ApiGeometry,
  type AreaGeometry,
  type Bounds,
  type DrawStatus,
  type Feature,
  type GeoPoint,
  type LegendEntry,
  type LotOnMap,
  type LotProps,
  type LotRow,
  type MapShape,
  type MapView,
  type NotOnMapReason,
  type PointGeometry,
  type RankPin,
  type RankRow,
  type RankedLot,
  type ZoneLots,
  type ZoneLotsState,
  type ZoneMarker,
  type ZoneProps,
  type ZoneRow,
} from "@/lib/dalila-map-types";
import { direction } from "@/lib/locale";

export interface MapViewInput {
  zones: ZoneMarker[] | null;
  zoneLots: ReadonlyMap<number, ZoneLotsState>;
  ranked: readonly RankedLot[];
  selectedZone: number | null;
  locale: AppLocale;
}

const FAN_STEP = 40;
/** Approximate pins sit above the zone dot, which is drawn at the same stored point. */
const APPROX_LIFT = 26;
/** Vertical gap between stacked approximate pins. */
const STACK_STEP = 30;
const POSITION_SCALE = 1e7;

function inRange(lon: number, lat: number): boolean {
  return (
    Number.isFinite(lon) &&
    Number.isFinite(lat) &&
    lon >= -180 &&
    lon <= 180 &&
    lat >= -MAX_MERCATOR_LAT &&
    lat <= MAX_MERCATOR_LAT
  );
}

function pointInRange(p: GeoPoint | null): p is GeoPoint {
  return p !== null && inRange(p.lon, p.lat);
}

type Position = [number, number];

/** Positions of a well-formed ring list, or null when the structure is malformed. */
function ringPositions(rings: unknown): Position[] | null {
  if (!Array.isArray(rings) || rings.length === 0) return null;
  const out: Position[] = [];
  for (const ring of rings) {
    if (!Array.isArray(ring) || ring.length < 4) return null;
    for (const pos of ring) {
      if (!Array.isArray(pos) || pos.length < 2) return null;
      if (typeof pos[0] !== "number" || typeof pos[1] !== "number") return null;
      out.push([pos[0], pos[1]]);
    }
  }
  return out;
}

/** All positions of a Polygon or MultiPolygon, or null when it is not one or is malformed. */
function areaPositions(geometry: ApiGeometry | null): Position[] | null {
  if (!geometry) return null;
  if (geometry.type === "Polygon") return ringPositions(geometry.coordinates);
  if (geometry.type === "MultiPolygon") {
    const polygons = geometry.coordinates;
    if (!Array.isArray(polygons) || polygons.length === 0) return null;
    const out: Position[] = [];
    for (const polygon of polygons) {
      const part = ringPositions(polygon);
      if (!part) return null;
      out.push(...part);
    }
    return out;
  }
  return null;
}

/** How a footprint can be drawn: `ok` only for a well-formed, in-range Polygon or MultiPolygon. */
export function drawable(shape: MapShape): DrawStatus {
  if (shape.status !== "ok") return shape.status;
  const positions = areaPositions(shape.geometry);
  if (!positions) return "invalid";
  return positions.every(([lon, lat]) => inRange(lon, lat)) ? "ok" : "out_of_range";
}

/** Bounds of the drawable positions of the geometries and of the points; null when there is none. */
export function boundsOf(geometries: readonly ApiGeometry[], points: readonly GeoPoint[]): Bounds | null {
  let west = Infinity;
  let south = Infinity;
  let east = -Infinity;
  let north = -Infinity;
  const add = (lon: number, lat: number): void => {
    if (!inRange(lon, lat)) return;
    west = Math.min(west, lon);
    east = Math.max(east, lon);
    south = Math.min(south, lat);
    north = Math.max(north, lat);
  };
  for (const geometry of geometries) {
    for (const [lon, lat] of areaPositions(geometry) ?? []) add(lon, lat);
  }
  for (const p of points) add(p.lon, p.lat);
  if (!Number.isFinite(west)) return null;
  return [[west, south], [east, north]];
}

/** The zone's name in the locale (Arabic for `ar`, French otherwise), the other name when that one is null. */
export function zoneName(marker: ZoneMarker | undefined, locale: AppLocale): string | null {
  if (!marker) return null;
  const [first, second] = locale === "ar" ? [marker.name_ar, marker.name_fr] : [marker.name_fr, marker.name_ar];
  return first ?? second ?? null;
}

function centreOf(geometry: ApiGeometry): GeoPoint | null {
  const bounds = boundsOf([geometry], []);
  if (!bounds) return null;
  return { lon: (bounds[0][0] + bounds[1][0]) / 2, lat: (bounds[0][1] + bounds[1][1]) / 2 };
}

function rankedZoneName(lot: RankedLot, marker: ZoneMarker | undefined, locale: AppLocale): string | null {
  const [first, second] = locale === "ar" ? [lot.zone_name_ar, lot.zone_name_fr] : [lot.zone_name_fr, lot.zone_name_ar];
  return first ?? second ?? zoneName(marker, locale);
}

function footprintStatus(lot: LotOnMap): DrawStatus {
  const statuses = lot.footprints.map(drawable);
  if (statuses.includes("ok")) return "ok";
  return statuses.find((s) => s !== "ok") ?? lot.footprint_status;
}

interface Placement {
  position: GeoPoint | null;
  approximate: boolean;
  reason: NotOnMapReason | null;
  geometries: ApiGeometry[];
}

export function buildMapView(input: MapViewInput): MapView {
  const { zones, zoneLots, ranked, selectedZone, locale } = input;
  const markers = new Map<number, ZoneMarker>((zones ?? []).map((z) => [z.code, z]));

  // Zones
  const zoneFeatures: Feature<PointGeometry, ZoneProps>[] = [];
  const zoneRows: ZoneRow[] = [];
  for (const zone of zones ?? []) {
    const placed = pointInRange(zone.centre);
    if (placed && zone.centre) {
      zoneFeatures.push({
        type: "Feature",
        geometry: { type: "Point", coordinates: [zone.centre.lon, zone.centre.lat] },
        properties: { code: zone.code, selected: zone.code === selectedZone },
      });
    }
    zoneRows.push({ code: zone.code, name: zoneName(zone, locale), placed, lots: zoneLots.get(zone.code) ?? null });
  }
  const zonesNotPlaced = (zones ?? []).length - zoneFeatures.length;

  // Loaded lots of ok zones, in zone order of the map state
  const loaded: ZoneLots[] = [];
  for (const state of zoneLots.values()) if (state.ok === true) loaded.push(state.data);
  const orderIndex = new Map<number, number>((zones ?? []).map((z, i) => [z.code, i]));
  loaded.sort(
    (a, b) => (orderIndex.get(a.zone_code) ?? Infinity) - (orderIndex.get(b.zone_code) ?? Infinity),
  );
  const allCodes = loaded.flatMap((z) => z.lots.map((l) => l.state_code));

  const rankByKey = new Map<string, number>();
  for (const r of ranked) {
    if (r.zone_code !== null) rankByKey.set(`${r.zone_code}:${r.lot_id}`, r.rank);
  }

  const lotFeatures: Feature<AreaGeometry, LotProps>[] = [];
  const lotRows: LotRow[] = [];
  const drawableByZone = new Map<number, number>();
  for (const zone of loaded) {
    for (const lot of zone.lots) {
      const styleClass = styleClassFor(lot.state_code, allCodes);
      const rank = rankByKey.get(`${zone.zone_code}:${lot.lot_id}`) ?? 0;
      const status = footprintStatus(lot);
      for (const shape of lot.footprints) {
        if (drawable(shape) !== "ok" || !shape.geometry) continue;
        lotFeatures.push({
          type: "Feature",
          geometry: shape.geometry as AreaGeometry,
          properties: { lot_id: lot.lot_id, zone_code: zone.zone_code, styleClass, rank },
        });
      }
      if (status === "ok") drawableByZone.set(zone.zone_code, (drawableByZone.get(zone.zone_code) ?? 0) + 1);
      lotRows.push({
        lot_id: lot.lot_id,
        lot_number: lot.lot_number,
        zone_code: zone.zone_code,
        zone_name: zoneName(markers.get(zone.zone_code), locale),
        state_code: lot.state_code,
        styleClass,
        status,
        rank: rank === 0 ? null : rank,
      });
    }
  }

  // Ranked lots
  const place = (lot: RankedLot): Placement => {
    const none = (reason: NotOnMapReason): Placement => ({ position: null, approximate: false, reason, geometries: [] });
    if (lot.zone_code === null) return none("no_zone");
    const state = zoneLots.get(lot.zone_code);
    if (!state || state.ok === null) return none("loading");
    if (!state.ok) return none("zone_unavailable");
    const found = state.data.lots.find((l) => l.lot_id === lot.lot_id);
    if (!found) return none("not_in_zone");
    const geometries = found.footprints
      .filter((s) => drawable(s) === "ok" && s.geometry)
      .map((s) => s.geometry as ApiGeometry);
    const first = geometries[0] ? centreOf(geometries[0]) : null;
    if (first) return { position: first, approximate: false, reason: null, geometries };
    const centre = markers.get(lot.zone_code)?.centre ?? null;
    if (pointInRange(centre)) return { position: centre, approximate: true, reason: null, geometries: [] };
    return none("no_position");
  };

  const rankRows: RankRow[] = [];
  const pins: RankPin[] = [];
  const fitGeometries: ApiGeometry[] = [];
  const fitPoints: GeoPoint[] = [];
  for (const lot of ranked) {
    const placement = place(lot);
    const placed = placement.position !== null;
    rankRows.push({
      rank: lot.rank,
      lot_id: lot.lot_id,
      zone_code: lot.zone_code,
      zone_name: rankedZoneName(lot, lot.zone_code === null ? undefined : markers.get(lot.zone_code), locale),
      placed,
      approximate: placed && placement.approximate,
      reason: placement.reason,
    });
    if (placement.position && lot.zone_code !== null) {
      pins.push({
        rank: lot.rank,
        lot_id: lot.lot_id,
        zone_code: lot.zone_code,
        position: placement.position,
        approximate: placement.approximate,
        offset: [0, 0],
      });
      fitGeometries.push(...placement.geometries);
      if (placement.approximate) fitPoints.push(placement.position);
    }
  }

  // Spread pins sharing a position, in rank order
  const mirror = direction(locale) === "rtl";
  const groups = new Map<string, RankPin[]>();
  for (const pin of pins) {
    const key = `${Math.round(pin.position.lon * POSITION_SCALE)}:${Math.round(pin.position.lat * POSITION_SCALE)}`;
    const group = groups.get(key);
    if (group) group.push(pin);
    else groups.set(key, [pin]);
  }
  for (const group of groups.values()) {
    const byRank = [...group].sort((a, b) => a.rank - b.rank);
    // exact pins fan out horizontally; approximate pins stack above the dot, rank 1 on top
    const exact = byRank.filter((pin) => !pin.approximate);
    const approx = byRank.filter((pin) => pin.approximate);
    exact.forEach((pin, i) => {
      const x = (i - (exact.length - 1) / 2) * FAN_STEP;
      pin.offset = [x === 0 ? 0 : mirror ? -x : x, 0];
    });
    approx.forEach((pin, i) => {
      pin.offset = [0, -(APPROX_LIFT + (approx.length - 1 - i) * STACK_STEP)];
    });
  }

  // Legend
  const legend: LegendEntry[] = [];
  for (const styleClass of STYLE_CLASSES) {
    const rows = lotRows.filter((r) => r.styleClass === styleClass);
    if (rows.length === 0) continue;
    const isCoded = styleClass !== "other" && styleClass !== "none";
    legend.push({ styleClass, code: isCoded ? rows[0].state_code : null, count: rows.length });
  }

  // Fit
  let fitBounds: Bounds | null = null;
  let fitKey = "default";
  if (pins.length > 0) {
    fitBounds = boundsOf(fitGeometries, fitPoints);
    fitKey = "ranked:" + pins.map((p) => p.lot_id + (p.approximate ? "~" : "")).join(",");
  } else {
    if (selectedZone !== null) {
      const zoneGeometries = lotFeatures
        .filter((f) => f.properties.zone_code === selectedZone)
        .map((f) => f.geometry);
      fitBounds = boundsOf(zoneGeometries, []);
      fitKey = `zone:${selectedZone}:${drawableByZone.get(selectedZone) ?? 0}`;
    }
    if (!fitBounds) {
      const centres = zoneFeatures.map((f) => ({ lon: f.geometry.coordinates[0], lat: f.geometry.coordinates[1] }));
      fitBounds = boundsOf([], centres);
      if (selectedZone === null) fitKey = centres.length > 0 ? `zones:${centres.length}` : "default";
    }
  }

  return {
    zones: { type: "FeatureCollection", features: zoneFeatures },
    lots: { type: "FeatureCollection", features: lotFeatures },
    pins,
    ranked: rankRows,
    lotRows,
    zoneRows,
    legend,
    zonesNotPlaced,
    hasApproximate: pins.some((p) => p.approximate),
    fitBounds,
    fitKey,
  };
}

