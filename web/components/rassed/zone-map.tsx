import type { AppLocale } from "@/i18n/routing";
import type { Dir } from "@/lib/chart-scale";
import { formatNumber } from "@/lib/format";
import { headingValues } from "@/lib/rassed-dashboard";
import type { GovernorateProgress, ZoneMapData } from "@/lib/rassed-phase-two";
import { GRID_COLS, GRID_ROWS, placeGovernorates, tileColumn, tileRow } from "@/lib/zone-map";

import { ChartBadges } from "./chart-badges";
import { DataTable } from "./data-table";
import "./phase-two.css";
import "./zone-map.css";

type Translate = (key: string, values?: Record<string, string | number>) => string;

const UNSET = "unset";

/**
 * Lot progress per governorate on a tile grid of Tunisia, with the zone list below. The numbers are the tracking
 * data of AFI, counted by the platform; the badge says how many of the lot locations are still only proposed.
 */
export function ZoneMap({ map, locale, t }: { map: ZoneMapData; locale: AppLocale; t: Translate }) {
  const dir: Dir = locale === "ar" ? "rtl" : "ltr";
  const heading = t(`charts.headings.${map.heading.key}`, headingValues(map.heading, locale, (s) => s));
  const { placed, unplaced } = placeGovernorates(map.governorates);
  const maxLots = Math.max(1, ...map.governorates.map((g) => g.lots));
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
      <div
        className="tile-grid"
        role="list"
        aria-label={t("charts.phaseTwo.zones.mapLabel")}
        style={{ gridTemplateColumns: `repeat(${GRID_COLS}, 1fr)`, gridTemplateRows: `repeat(${GRID_ROWS}, auto)` }}
      >
        {placed.map(({ name, tile, entry }) => (
          <div
            key={name}
            role="listitem"
            className="tile"
            data-governorate={name}
            data-lots={entry.lots}
            data-signed={entry.signed}
            style={{
              gridColumn: tileColumn(tile, dir),
              gridRow: tileRow(tile),
              ["--share" as string]: String(Math.round((entry.lots / maxLots) * 100) / 100),
            }}
          >
            <span className="tile-name">{name}</span>
            <span className="tile-count">
              {n(entry.signed)}/{n(entry.lots)}
            </span>
          </div>
        ))}
      </div>
      {unplaced.length > 0 ? (
        <section className="unplaced" data-testid="zones-unplaced">
          <h4>{t("charts.phaseTwo.zones.unplaced")}</h4>
          <p className="unit-note">{t("charts.phaseTwo.zones.unplacedNote")}</p>
          <ul>
            {unplaced.map((g) => (
              <li key={g.governorate ?? ""} data-governorate={g.governorate ?? ""}>
                {governorateName(g)} : {n(g.signed)}/{n(g.lots)} {t("charts.phaseTwo.zones.signed")}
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
