import type { AppLocale } from "@/i18n/routing";
import { linearScale, niceMax, textAnchor, type Dir } from "@/lib/chart-scale";
import { formatMonth, formatNumber } from "@/lib/format";
import { headingValues } from "@/lib/rassed-dashboard";
import type { BudgetSeries } from "@/lib/rassed-phase-two";

import { ChartBadges } from "./chart-badges";
import { DataTable } from "./data-table";
import "./phase-two.css";

type Translate = (key: string, values?: Record<string, string | number>) => string;

const WIDTH = 640;
const HEIGHT = 280;
const MARGIN_X = 84;
const TOP = 20;
const BOTTOM = HEIGHT - 40;
const LABEL_GAP = 13;

const round = (v: number) => Math.round(v * 100) / 100;

const LINES = [
  { key: "committed", cum: "committed_cum" },
  { key: "paid", cum: "paid_cum" },
] as const;

/** Committed vs paid, cumulative per month. The platform sums; every drawn value is one of its points. */
export function BudgetChart({ series, locale, t }: { series: BudgetSeries; locale: AppLocale; t: Translate }) {
  const dir: Dir = locale === "ar" ? "rtl" : "ltr";
  const heading = t(`charts.headings.${series.heading.key}`, headingValues(series.heading, locale, (s) => s));
  const head = (
    <>
      <h3 className="chart-title">{t("charts.phaseTwo.budget.title")}</h3>
      <ChartBadges badge={t("charts.phaseTwo.budget.badge")} tone="sample" filtersApply={series.filters_apply} t={t} />
      <p className="chart-heading">{heading}</p>
    </>
  );
  const undated =
    series.undated > 0 ? <p className="chart-notes">{t("charts.phaseTwo.budget.undated", { count: series.undated })}</p> : null;
  const points = series.points;
  if (points.length === 0)
    return (
      <figure className="phase-two-chart" data-testid="chart-budget">
        {head}
        {undated}
      </figure>
    );

  const top = niceMax(Math.max(1, ...points.flatMap((p) => [p.committed_cum, p.paid_cum])));
  const x = linearScale(0, Math.max(1, points.length - 1), MARGIN_X, WIDTH - MARGIN_X, dir);
  const y = linearScale(0, top, BOTTOM, TOP, "ltr");
  const last = points[points.length - 1];
  const endX = x(points.length - 1);
  const offset = dir === "rtl" ? -6 : 6;
  const ys = LINES.map((line) => y(last[line.cum]) + 4);
  if (Math.abs(ys[0] - ys[1]) < LABEL_GAP) ys[ys[0] <= ys[1] ? 1 : 0] = Math.min(ys[0], ys[1]) + LABEL_GAP;
  const stride = Math.max(1, Math.ceil(points.length / 6));
  const yAxisX = dir === "rtl" ? WIDTH - MARGIN_X + 12 : MARGIN_X - 12;
  const rows = points.map((p) => ({
    key: p.month,
    cells: [formatMonth(p.month, locale), formatNumber(p.committed_cum, locale), formatNumber(p.paid_cum, locale)],
  }));

  return (
    <figure className="phase-two-chart" data-testid="chart-budget" data-dir={dir}>
      {head}
      <ul className="legend" aria-hidden="true">
        {LINES.map((line) => (
          <li key={line.key}>{t(`charts.phaseTwo.budget.${line.key}`)}</li>
        ))}
      </ul>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={t("charts.phaseTwo.budget.title")} data-dir={dir}>
        {[0, top / 2, top].map((v) => (
          <g key={v}>
            <line className={v === 0 ? "axis" : "grid"} x1={MARGIN_X - 8} x2={WIDTH - MARGIN_X + 8} y1={y(v)} y2={y(v)} />
            <text className="tick" x={yAxisX} y={y(v) + 4} textAnchor={textAnchor(dir, "end")}>
              {formatNumber(v, locale)}
            </text>
          </g>
        ))}
        {points.map((p, i) =>
          i % stride === 0 ? (
            <text key={p.month} className="tick" x={round(x(i))} y={BOTTOM + 18} textAnchor="middle">
              {formatMonth(p.month, locale)}
            </text>
          ) : null,
        )}
        {LINES.map((line) => (
          <polyline
            key={line.key}
            className={`line line-${line.key}`}
            data-series={line.key}
            points={points.map((p, i) => `${round(x(i))},${round(y(p[line.cum]))}`).join(" ")}
          />
        ))}
        {LINES.map((line, i) => (
          <g key={line.key}>
            <text className="datum" data-row={last.month} x={round(endX + offset)} y={round(ys[i])} textAnchor={textAnchor(dir, "start")}>
              {formatNumber(last[line.cum], locale)}
            </text>
            <text className="series-name" x={round(endX + offset)} y={round(ys[i] + 11)} textAnchor={textAnchor(dir, "start")}>
              {t(`charts.phaseTwo.budget.${line.key}`)}
            </text>
          </g>
        ))}
      </svg>
      {undated}
      <p className="unit-note">{t("charts.phaseTwo.budget.unitNote")}</p>
      <DataTable
        id="budget-data"
        summary={t("charts.seeData")}
        caption={t("charts.phaseTwo.budget.title")}
        columns={[
          t("charts.phaseTwo.budget.columns.month"),
          t("charts.phaseTwo.budget.columns.committed"),
          t("charts.phaseTwo.budget.columns.paid"),
        ]}
        rows={rows}
      />
    </figure>
  );
}
