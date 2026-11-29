"use client";

import "maplibre-gl/dist/maplibre-gl.css";
import "./dalila-map.css";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { mountMap, type MapEngine, type MapLib } from "@/components/dalila/map-engine";
import { MapLegend } from "@/components/dalila/map-legend";
import { MapRankedList } from "@/components/dalila/map-ranked-list";
import { loadZoneLots } from "@/app/[locale]/(dalila)/dalila/map-actions";
import type { AppLocale } from "@/i18n/routing";
import { buildMapView } from "@/lib/dalila-map-view";
import { buildStyle } from "@/lib/dalila-map-style";
import type {
  BasemapConfig,
  RankedLot,
  ZoneLotsResult,
  ZoneLotsState,
  ZoneMarker,
} from "@/lib/dalila-map-types";
import { direction } from "@/lib/locale";

type LoadMapLib = () => Promise<MapLib | { default: MapLib }>;

const defaultLoadMapLib: LoadMapLib = () => import("maplibre-gl");

export interface DalilaMapProps {
  locale: AppLocale;
  zones: ZoneMarker[] | null;
  ranked: RankedLot[];
  basemap: BasemapConfig | null;
  loadLots?: (code: number) => Promise<ZoneLotsResult>;
  loadMapLib?: LoadMapLib;
  /** Test seed; the page leaves it out. */
  initialZoneLots?: ReadonlyMap<number, ZoneLotsResult>;
}

/** The zone and lot map: draws the view built by code, never ranks or computes anything about a lot. */
export function DalilaMap({
  locale,
  zones,
  ranked,
  basemap,
  loadLots = loadZoneLots,
  loadMapLib = defaultLoadMapLib,
  initialZoneLots,
}: DalilaMapProps) {
  const t = useTranslations("dalila.map");
  const titleId = useId();
  const containerRef = useRef<HTMLDivElement>(null);
  const cache = useRef<Map<number, ZoneLotsState>>(new Map(initialZoneLots ?? []));
  const mounted = useRef(true);
  const rankedLoaded = useRef<Set<number>>(new Set());
  const hadRanked = useRef(false);
  const [zoneLots, setZoneLots] = useState<Map<number, ZoneLotsState>>(() => new Map(cache.current));
  const [selectedZone, setSelectedZone] = useState<number | null>(null);
  const [engine, setEngine] = useState<MapEngine | null>(null);
  const [engineFailed, setEngineFailed] = useState(false);

  const fetchZone = useCallback(
    (code: number) => {
      cache.current.set(code, { ok: null });
      setZoneLots(new Map(cache.current));
      let result: Promise<ZoneLotsResult>;
      try {
        result = loadLots(code);
      } catch {
        result = Promise.reject(new Error("load failed"));
      }
      result
        .catch((): ZoneLotsResult => ({ ok: false, reason: "unavailable" }))
        .then((state) => {
          if (!mounted.current) return;
          cache.current.set(code, state);
          setZoneLots(new Map(cache.current));
        });
    },
    [loadLots],
  );

  const pickZone = useCallback(
    (code: number) => {
      setSelectedZone(code);
      rankedLoaded.current.delete(code);
      const state = cache.current.get(code);
      if (state === undefined || state.ok === false) fetchZone(code);
    },
    [fetchZone],
  );
  const pickRef = useRef(pickZone);
  pickRef.current = pickZone;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    const codes = new Set<number>();
    for (const lot of ranked) if (lot.zone_code !== null) codes.add(lot.zone_code);
    if (selectedZone !== null) codes.add(selectedZone);
    for (const code of codes) {
      if (cache.current.has(code)) continue;
      if (code !== selectedZone) rankedLoaded.current.add(code);
      fetchZone(code);
    }
  }, [ranked, selectedZone, fetchZone]);

  // A restart empties the ranked list: drop the lots loaded for it; the fit key leaves its ranked value, so the view refits
  useEffect(() => {
    if (ranked.length > 0) {
      hadRanked.current = true;
      return;
    }
    if (!hadRanked.current) return;
    hadRanked.current = false;
    for (const code of rankedLoaded.current) cache.current.delete(code);
    rankedLoaded.current.clear();
    setZoneLots(new Map(cache.current));
  }, [ranked]);

  const view = useMemo(
    () => buildMapView({ zones, zoneLots, ranked, selectedZone, locale }),
    [zones, zoneLots, ranked, selectedZone, locale],
  );

  useEffect(() => {
    let cancelled = false;
    let created: MapEngine | null = null;
    loadMapLib()
      .then((mod) => {
        const container = containerRef.current;
        if (cancelled || !container) return;
        const lib = "default" in mod && mod.default ? mod.default : (mod as MapLib);
        created = mountMap(lib, container, {
          style: buildStyle(basemap),
          dir: direction(locale),
          labels: {
            mapLabel: t("label"),
            zoomIn: t("controls.zoomIn"),
            zoomOut: t("controls.zoomOut"),
            resetBearing: t("controls.resetBearing"),
            toggleAttribution: t("controls.toggleAttribution"),
            rankMarker: (pin) => t("rankMarker", { rank: pin.rank, lot: pin.lot_id }),
          },
          onZoneClick: (code) => pickRef.current(code),
        });
        if (cancelled) {
          created.destroy();
          return;
        }
        setEngine(created);
      })
      .catch(() => {
        if (!cancelled) setEngineFailed(true);
      });
    return () => {
      cancelled = true;
      created?.destroy();
    };
    // the engine is mounted once; the view reaches it through the render effect
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    engine?.render(view);
  }, [engine, view]);

  const selectedState = selectedZone === null ? null : (zoneLots.get(selectedZone) ?? null);

  return (
    <section className="dalila-map" aria-labelledby={titleId}>
      <h3 id={titleId}>{t("title")}</h3>
      {engineFailed ? (
        <p className="dalila-map-notice" role="status">
          {t("unavailable")}
        </p>
      ) : (
        <div className="dalila-map-canvas" ref={containerRef} />
      )}
      {zones === null && (
        <p className="dalila-map-notice" role="status">
          {t("zonesUnavailable")}
        </p>
      )}
      <MapRankedList rows={view.ranked} t={t} />
      {zones !== null && (
        <section className="dalila-map-zones" aria-label={t("zonesTitle")}>
          <h3>{t("zonesTitle")}</h3>
          <ul className="wi-chips">
            {view.zoneRows.map((row) => {
              const name = row.name ?? t("zoneName", { code: row.code });
              const selected = row.code === selectedZone;
              return (
                <li key={row.code}>
                  <button
                    type="button"
                    className={selected ? "wi-chip is-on" : "wi-chip"}
                    aria-pressed={selected}
                    data-zone={row.code}
                    onClick={() => pickZone(row.code)}
                  >
                    {t("showZoneLots", { zone: name })}
                  </button>
                  {selected && selectedState?.ok === null && (
                    <span role="status">{t("loadingLots", { zone: name })}</span>
                  )}
                  {selected && selectedState?.ok === false && (
                    <span role="status">{t("zoneLotsUnavailable", { zone: name })}</span>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}
      <MapLegend
        legend={view.legend}
        lotRows={view.lotRows}
        zonesNotPlaced={view.zonesNotPlaced}
        hasApproximate={view.hasApproximate}
        hasRanked={view.ranked.length > 0}
        t={t}
      />
    </section>
  );
}
