import type { StyleSpecification } from "maplibre-gl";
import {
  LAYER_LOTS_FILL,
  LAYER_LOTS_RANKED,
  LAYER_ZONES_CIRCLE,
  FILL_OPACITY,
  LINE_WIDTH,
  RANKED_COLOUR,
  RANKED_WIDTH,
  SOURCE_LOTS,
  SOURCE_ZONES,
  STATE_STYLES,
  TUNISIA_BOUNDS,
  ZONE_FILL,
  ZONE_RADIUS,
  ZONE_RADIUS_SELECTED,
  ZONE_STROKE,
  layerLotsLine,
  type MapStyle,
} from "@/lib/dalila-map-style";
import { STYLE_CLASSES, type MapView, type RankPin } from "@/lib/dalila-map-types";

export type MapLib = typeof import("maplibre-gl");

export interface MapLabels {
  mapLabel: string;
  zoomIn: string;
  zoomOut: string;
  resetBearing: string;
  toggleAttribution: string;
  rankMarker: (pin: RankPin) => string;
}

export interface MapEngine {
  render(view: MapView): void;
  destroy(): void;
}

interface MountOptions {
  style: MapStyle;
  dir: "ltr" | "rtl";
  labels: MapLabels;
  onZoneClick: (code: number) => void;
}

const EMPTY = { type: "FeatureCollection", features: [] } as const;

export function mountMap(lib: MapLib, container: HTMLElement, opts: MountOptions): MapEngine {
  const { labels, dir } = opts;
  const map = new lib.Map({
    container,
    style: opts.style as unknown as StyleSpecification,
    bounds: TUNISIA_BOUNDS,
    attributionControl: false,
    dragRotate: false,
    touchPitch: false,
    locale: {
      "NavigationControl.ZoomIn": labels.zoomIn,
      "NavigationControl.ZoomOut": labels.zoomOut,
      "NavigationControl.ResetBearing": labels.resetBearing,
      "AttributionControl.ToggleAttribution": labels.toggleAttribution,
    },
  });
  const rtl = dir === "rtl";
  map.touchZoomRotate.disableRotation();
  map.addControl(new lib.NavigationControl({ showCompass: false }), rtl ? "top-left" : "top-right");
  map.addControl(new lib.AttributionControl({ compact: true }), rtl ? "bottom-left" : "bottom-right");
  container.setAttribute("aria-label", labels.mapLabel);

  let loaded = false;
  let destroyed = false;
  let pending: MapView | null = null;
  let fittedKey: string | null = null;
  let markers: InstanceType<MapLib["Marker"]>[] = [];

  function clearMarkers(): void {
    for (const marker of markers) marker.remove();
    markers = [];
  }

  function apply(view: MapView): void {
    (map.getSource(SOURCE_ZONES) as { setData(d: unknown): void } | undefined)?.setData(view.zones);
    (map.getSource(SOURCE_LOTS) as { setData(d: unknown): void } | undefined)?.setData(view.lots);
    clearMarkers();
    for (const pin of view.pins) {
      const element = document.createElement("div");
      element.className = "dalila-rank-marker";
      element.dataset.rank = String(pin.rank);
      element.dataset.lot = String(pin.lot_id);
      element.dataset.approximate = String(pin.approximate);
      element.setAttribute("role", "img");
      element.setAttribute("aria-label", labels.rankMarker(pin));
      element.textContent = String(pin.rank);
      markers.push(
        new lib.Marker({ element, offset: pin.offset })
          .setLngLat([pin.position.lon, pin.position.lat])
          .addTo(map),
      );
    }
    if (view.fitKey !== fittedKey) {
      fittedKey = view.fitKey;
      map.fitBounds(view.fitBounds ?? TUNISIA_BOUNDS, { padding: 48, maxZoom: 16 });
    }
  }

  map.on("load", () => {
    if (destroyed) return;
    map.addSource(SOURCE_ZONES, { type: "geojson", data: EMPTY as never });
    map.addSource(SOURCE_LOTS, { type: "geojson", data: EMPTY as never });
    map.addLayer({
      id: LAYER_LOTS_FILL,
      type: "fill",
      source: SOURCE_LOTS,
      paint: {
        "fill-color": [
          "match",
          ["get", "styleClass"],
          ...STYLE_CLASSES.flatMap((c) => [c, STATE_STYLES[c].colour]),
          STATE_STYLES.none.colour,
        ] as never,
        "fill-opacity": FILL_OPACITY,
      },
    });
    for (const styleClass of STYLE_CLASSES) {
      const { colour, dash } = STATE_STYLES[styleClass];
      map.addLayer({
        id: layerLotsLine(styleClass),
        type: "line",
        source: SOURCE_LOTS,
        filter: ["==", ["get", "styleClass"], styleClass],
        paint: {
          "line-color": colour,
          "line-width": LINE_WIDTH,
          ...(dash ? { "line-dasharray": dash } : {}),
        },
      });
    }
    map.addLayer({
      id: LAYER_LOTS_RANKED,
      type: "line",
      source: SOURCE_LOTS,
      filter: [">", ["get", "rank"], 0],
      paint: { "line-color": RANKED_COLOUR, "line-width": RANKED_WIDTH },
    });
    map.addLayer({
      id: LAYER_ZONES_CIRCLE,
      type: "circle",
      source: SOURCE_ZONES,
      paint: {
        "circle-color": ZONE_FILL,
        "circle-stroke-color": ZONE_STROKE,
        "circle-stroke-width": 2,
        "circle-radius": ["case", ["boolean", ["get", "selected"], false], ZONE_RADIUS_SELECTED, ZONE_RADIUS],
      },
    });
    map.on("click", LAYER_ZONES_CIRCLE, (event) => {
      const code = event.features?.[0]?.properties?.code;
      if (typeof code === "number") opts.onZoneClick(code);
    });
    loaded = true;
    if (pending) apply(pending);
  });

  return {
    render(view) {
      if (destroyed) return;
      pending = view;
      if (loaded) apply(view);
    },
    destroy() {
      if (destroyed) return;
      destroyed = true;
      clearMarkers();
      map.remove();
    },
  };
}
