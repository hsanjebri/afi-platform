import type { AppLocale } from "@/i18n/routing";
import { linearScale, niceMax, textAnchor, type Dir } from "@/lib/chart-scale";
import { formatNumber } from "@/lib/format";
import { headingValues } from "@/lib/rassed-dashboard";
import type { PenaltyExposure } from "@/lib/rassed-phase-two";

import { ChartBadges } from "./chart-badges";
import { DataTable } from "./data-table";
import "./phase-two.css";

type Translate = (key: string, values?: Record<string, string | number>) => string;

const WIDTH = 640;
const HEIGHT = 280;
const MARGIN_X = 72;
const TOP = 24;
const BOTTOM = HEIGHT - 40;

const round = (v: number) => Math.round(v * 100) / 100;

/**
 * One bar per sample contract: the filled bar is the penalty due, the dashed ghost is what it would be without
 * the cap, and the mark is THIS contract's cap, all as a share of the contract value. The cap is read from the payload, never recomputed here.
 */
export function PenaltyChart({ chart, locale, t }: { chart: PenaltyExposure; locale: AppLocale; t: Translate }) {
  const dir: Dir = locale === "ar" ? "rtl" : "ltr";
  const heading = t(`charts.headings.${chart.heading.key}`, headingValues(chart.heading, locale, (s) => s));
  const head = (
    <>
      <h3 className="chart-title">{t("charts.phaseTwo.penalties.title")}</h3>
      <ChartBadges badge={t("charts.phaseTwo.penalties.badge")} tone="sample" filtersApply={chart.filters_apply} t={t} />
      <p className="chart-heading">{heading}</p>
    </>
  );
  const bars = chart.bars;
  const counts = t("charts.phaseTwo.penalties.counts", {
    late: chart.late_contracts,
    contracts: chart.contracts,
    notComputable: chart.not_computable,
  });
  if (bars.length === 0)
    return (
      <figure className="phase-two-chart" data-testid="chart-penalties" data-dir={dir}>
        {head}
        {chart.contracts > 0 && <p className="chart-notes">{counts}</p>}
      </figure>
    );

  const top = niceMax(Math.max(0, ...bars.flatMap((b) => [b.penalty_pct, b.uncapped_pct, b.cap_pct])));
  const band = (WIDTH - 2 * MARGIN_X) / bars.length;
  const x0 = linearScale(0, bars.length, MARGIN_X, WIDTH - MARGIN_X, dir);
  const y = linearScale(0, top, BOTTOM, TOP, "ltr");
  const barWidth = Math.min(44, band * 0.6);
  const yAxisX = dir === "rtl" ? WIDTH - MARGIN_X + 10 : MARGIN_X - 10;
  const rows = bars.map((b) => ({
    key: b.ref,
    cells: [
      b.ref,
      t(`charts.phaseTwo.penalties.states.${b.state}`),
      formatNumber(b.days_late, locale),
      formatNumber(b.penalty_pct, locale),
      formatNumber(b.uncapped_pct, locale),
      formatNumber(b.cap_pct, locale),
      t(b.capped ? "charts.phaseTwo.yes" : "charts.phaseTwo.no"),
    ],
  }));

  return (
    <figure className="phase-two-chart" data-testid="chart-penalties" data-dir={dir}>
      {head}
      <ul className="legend" aria-hidden="true">
        <li>{t("charts.phaseTwo.penalties.penalty")}</li>
        <li>{t("charts.phaseTwo.penalties.uncapped")}</li>
        <li>{t("charts.phaseTwo.penalties.cap")}</li>
      </ul>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={t("charts.phaseTwo.penalties.title")} data-dir={dir}>
        <text className="tick" x={yAxisX} y={TOP - 10} textAnchor={textAnchor(dir, "end")}>
          {t("charts.phaseTwo.penalties.axis")}
        </text>
        {[0, top / 2, top].map((v) => (
          <g key={v}>
            <line className={v === 0 ? "axis" : "grid"} x1={MARGIN_X - 8} x2={WIDTH - MARGIN_X + 8} y1={y(v)} y2={y(v)} />
            <text className="tick" x={yAxisX} y={y(v) + 4} textAnchor={textAnchor(dir, "end")}>
              {formatNumber(v, locale)}
            </text>
          </g>
        ))}
        {bars.map((b, i) => {
          const centre = (x0(i) + x0(i + 1)) / 2;
          const left = centre - barWidth / 2;
          return (
            <g key={b.ref} data-contract={b.ref}>
              <rect
                className="bar-ghost"
                data-uncapped-pct={b.uncapped_pct}
                x={round(left)}
                y={round(y(b.uncapped_pct))}
                width={round(barWidth)}
                height={round(BOTTOM - y(b.uncapped_pct))}
              />
              <rect
                className={`bar-penalty${b.capped ? " capped" : ""}`}
                data-penalty-pct={b.penalty_pct}
                data-capped={b.capped ? "true" : "false"}
                x={round(left)}
                y={round(y(b.penalty_pct))}
                width={round(barWidth)}
                height={round(BOTTOM - y(b.penalty_pct))}
              />
              <line
                className="cap-mark"
                data-cap-pct={b.cap_pct}
                x1={round(left - 4)}
                x2={round(left + barWidth + 4)}
                y1={round(y(b.cap_pct))}
                y2={round(y(b.cap_pct))}
              />
              <text className="datum" data-row={b.ref} x={round(centre)} y={round(Math.min(y(b.penalty_pct), y(b.cap_pct)) - 6)} textAnchor="middle">
                {formatNumber(b.penalty_pct, locale)}
              </text>
              <text className="tick" x={round(centre)} y={BOTTOM + 18} textAnchor="middle">
                {b.ref}
              </text>
            </g>
          );
        })}
      </svg>
      <p className="chart-notes">{counts}</p>
      <p className="unit-note">{t("charts.phaseTwo.penalties.unitNote")}</p>
      <DataTable
        id="penalties-data"
        summary={t("charts.seeData")}
        caption={t("charts.phaseTwo.penalties.title")}
        columns={[
          t("charts.phaseTwo.penalties.columns.contract"),
          t("charts.phaseTwo.penalties.columns.state"),
          t("charts.phaseTwo.penalties.columns.daysLate"),
          t("charts.phaseTwo.penalties.columns.penalty"),
          t("charts.phaseTwo.penalties.columns.uncapped"),
          t("charts.phaseTwo.penalties.columns.cap"),
          t("charts.phaseTwo.penalties.columns.capped"),
        ]}
        rows={rows}
      />
    </figure>
  );
}
