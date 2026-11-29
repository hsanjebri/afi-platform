import type { AppLocale } from "@/i18n/routing";
import type { Dir } from "@/lib/chart-scale";
import { formatNumber } from "@/lib/format";
import { headingValues } from "@/lib/rassed-dashboard";
import type { GovernorateProgress, ZoneMapData } from "@/lib/rassed-phase-two";
import type { PlacedGovernorate } from "@/lib/zone-map";
import { GOVERNORATE_SHAPES } from "@/lib/tunisia-map";
import { CALLOUTS, lotShare, placeGovernorates, VIEW_HEIGHT, VIEW_WIDTH } from "@/lib/zone-map";

import { ChartBadges } from "./chart-badges";
import { DataTable } from "./data-table";
import "./phase-two.css";
import "./zone-map.css";

type Translate = (key: string, values?: Record<string, string | number>) => string;

const UNSET = "unset";

/**
 * Lot progress per governorate on a map of Tunisia (fill = lots tracked, label = signed / lots), with the zone list below. The numbers are the tracking
 * data of AFI, counted by the platform; the badge says how many of the lot locations are still only proposed.
 */
export function ZoneMap({ map, locale, t }: { map: ZoneMapData; locale: AppLocale; t: Translate }) {
  const dir: Dir = locale === "ar" ? "rtl" : "ltr";
  const heading = t(`charts.headings.${map.heading.key}`, headingValues(map.heading, locale, (s) => s));
  const { placed, unplaced } = placeGovernorates(map.governorates);
  const maxLots = Math.max(1, ...placed.map((g) => g.entry.lots));
  const governorateName = (g: GovernorateProgress) => g.governorate ?? t("charts.phaseTwo.zones.noGovernorate");
  const zoneName = (zone: string) => (zone === UNSET ? t("charts.phaseTwo.zones.unsetZone") : zone);
  const n = (value: number) => formatNumber(value, locale);

  const head = (
    <>
      <h3 className="chart-title">{t("charts.phaseTwo.zones.title")}</h3>
      <ChartBadges
        badge={t("charts.phaseTwo.zones.badge", { proposed: map.proposed, validated: map.validated })}
        tone="tracking"
        filtersApply
        t={t}
      />
      <p className="chart-heading">{heading}</p>
    </>
  );
  const unlocated =
    map.unlocated > 0 ? <p className="chart-notes">{t("charts.phaseTwo.zones.unlocated", { count: map.unlocated })}</p> : null;
  if (map.governorates.length === 0)
    return (
      <figure className="phase-two-chart zone-map" data-testid="chart-zones">
        {head}
        {unlocated}
      </figure>
    );

  const rows = map.governorates.flatMap((g) =>
    g.zones.map((z) => ({
      key: `${g.governorate ?? ""}|${z.zone}`,
      cells: [
        governorateName(g),
        zoneName(z.zone),
        n(z.lots),
        n(z.signed),
        n(z.open),
        n(z.expired),
        n(z.unsuccessful),
        n(z.validated),
        n(z.proposed),
      ],
    })),
  );

  return (
    <figure className="phase-two-chart zone-map" data-testid="chart-zones" data-dir={dir}>
      {head}
      <TunisiaMap placed={placed} maxLots={maxLots} n={n} t={t} />
      {unplaced.length > 0 ? (
        <section className="unplaced" data-testid="zones-unplaced">
          <h4>{t("charts.phaseTwo.zones.unplaced")}</h4>
          <p className="unit-note">{t("charts.phaseTwo.zones.unplacedNote")}</p>
          <ul>
            {unplaced.map((g) => (
              <li key={g.governorate ?? ""} data-governorate={g.governorate ?? ""}>
                <bdi>{governorateName(g)}</bdi> : {n(g.signed)}/{n(g.lots)} {t("charts.phaseTwo.zones.signed")}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {unlocated}
      <p className="unit-note">{t("charts.phaseTwo.zones.unitNote")}</p>
      <DataTable
        id="zones-data"
        summary={t("charts.seeData")}
        caption={t("charts.phaseTwo.zones.title")}
        columns={[
          t("charts.phaseTwo.zones.columns.governorate"),
          t("charts.phaseTwo.zones.columns.zone"),
          t("charts.phaseTwo.zones.columns.lots"),
          t("charts.phaseTwo.zones.columns.signed"),
          t("charts.phaseTwo.zones.columns.open"),
          t("charts.phaseTwo.zones.columns.expired"),
          t("charts.phaseTwo.zones.columns.unsuccessful"),
          t("charts.phaseTwo.zones.columns.validated"),
          t("charts.phaseTwo.zones.columns.proposed"),
        ]}
        rows={rows}
      />
    </figure>
  );
}

/**
 * The 24 governorates from their real boundaries. Every shape is drawn, with or without lots, so the country stays
 * readable; a governorate with lots gets a fill in proportion to the busiest one and its signed / lots count. The
 * small governorates of Grand Tunis and Monastir carry their label in the sea, on a leader line.
 */
function TunisiaMap({
  placed,
  maxLots,
  n,
  t,
}: {
  placed: PlacedGovernorate[];
  maxLots: number;
  n: (value: number) => string;
  t: Translate;
}) {
  const byName = new Map(placed.map((p) => [p.name, p.entry]));
  const signedWord = t("charts.phaseTwo.zones.signed");
  return (
    <div className="map-frame">
      <svg
        className="tunisia-map"
        viewBox={`0 0 ${VIEW_WIDTH} ${VIEW_HEIGHT}`}
        role="list"
        aria-label={t("charts.phaseTwo.zones.mapLabel")}
        style={{ direction: "ltr" }}
      >
        {GOVERNORATE_SHAPES.map((shape) => {
          const entry = byName.get(shape.name);
          if (!entry)
            return (
              <path key={shape.name} className="gov empty" d={shape.d} aria-hidden="true">
                <title>{`${shape.name} : ${t("charts.phaseTwo.zones.legendNone")}`}</title>
              </path>
            );
          const share = lotShare(entry.lots, maxLots);
          const summary = `${shape.name} : ${n(entry.signed)}/${n(entry.lots)} ${signedWord}`;
          return (
            <g
              key={shape.name}
              role="listitem"
              aria-label={summary}
              className="gov tracked"
              data-governorate={shape.name}
              data-lots={entry.lots}
              data-signed={entry.signed}
              style={{ ["--share" as string]: String(share) }}
            >
              <title>{summary}</title>
              <path d={shape.d} />
            </g>
          );
        })}
        {GOVERNORATE_SHAPES.map((shape) => {
          const entry = byName.get(shape.name);
          const callout = CALLOUTS[shape.name];
          if (callout && !entry) return null;
          const at = callout ?? { x: shape.x, y: shape.y };
          const anchor = callout ? "start" : "middle";
          const dark = entry !== undefined && lotShare(entry.lots, maxLots) > 0.55 && !callout;
          return (
            <g key={`label-${shape.name}`} className={`gov-label${entry ? " has-lots" : ""}${dark ? " on-dark" : ""}`} aria-hidden="true">
              {callout ? <polyline className="leader" points={`${shape.x},${shape.y} ${callout.x - 4},${callout.y - 3}`} /> : null}
              <text x={at.x} y={at.y} textAnchor={anchor} className="gov-name">
                {shape.name}
              </text>
              {entry ? (
                <text x={at.x} y={at.y + 11} textAnchor={anchor} className="gov-count">
                  {`${n(entry.signed)}/${n(entry.lots)}`}
                </text>
              ) : null}
            </g>
          );
        })}
      </svg>
      <div className="map-legend" aria-hidden="true">
        <span className="swatch none" />
        <span>{t("charts.phaseTwo.zones.legendNone")}</span>
        <span className="ramp-label">{t("charts.phaseTwo.zones.legendFewer")}</span>
        <span className="ramp" />
        <span className="ramp-label">{t("charts.phaseTwo.zones.legendMore")}</span>
      </div>
      <p className="map-source">{t("charts.phaseTwo.zones.mapSource")}</p>
    </div>
  );
}
