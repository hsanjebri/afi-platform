import type { AppLocale } from "@/i18n/routing";
import { linearScale, niceMax, textAnchor, type Dir } from "@/lib/chart-scale";
import { formatMonth, formatNumber } from "@/lib/format";
import { headingValues, type MonthPoint, type SignedSeries } from "@/lib/rassed-dashboard";

import { DataTable } from "./data-table";
import "./signed-chart.css";

type Translate = (key: string, values?: Record<string, string | number>) => string;

type SignedChartProps = {
  series: SignedSeries;
  locale: AppLocale;
  /** Translator over the root of the catalogue: keys are "charts.signed.title" and so on. */
  t: Translate;
};

const WIDTH = 640;
const HEIGHT = 280;
const MARGIN_X = 72;
const TOP = 20;
const BOTTOM = HEIGHT - 40;
const LABEL_GAP = 13;

type LineKey = "planned" | "approved" | "signed";
const LINES: { key: LineKey; cum: "planned_cum" | "approved_cum" | "signed_cum" }[] = [
  { key: "planned", cum: "planned_cum" },
  { key: "approved", cum: "approved_cum" },
  { key: "signed", cum: "signed_cum" },
];

/** Moves labels apart vertically so line-end labels with close values stay readable. */
function spread(ys: number[]): number[] {
  const order = ys.map((y, i) => ({ y, i })).sort((a, b) => a.y - b.y);
  for (let k = 1; k < order.length; k += 1) {
    if (order[k].y - order[k - 1].y < LABEL_GAP) order[k].y = order[k - 1].y + LABEL_GAP;
  }
  const out = [...ys];
  for (const { y, i } of order) out[i] = y;
  return out;
}

export function SignedChart({ series, locale, t }: SignedChartProps) {
  const dir: Dir = locale === "ar" ? "rtl" : "ltr";
  const months: MonthPoint[] = series.months;
  const heading = t(
    `charts.headings.${series.heading.key}`,
    headingValues(series.heading, locale, (step) => t(`charts.steps.${step}`)),
  );
  const notes: { className?: string; text: string }[] = [];
  if (series.consultations_excluded > 0)
    notes.push({ text: t("charts.signed.consultationsExcluded", { count: series.consultations_excluded }) });
  if (series.plan_lines_without_month > 0)
    notes.push({ text: t("charts.signed.withoutMonth", { count: series.plan_lines_without_month }) });
  if (series.plan_lines_without_publish_month > 0)
    notes.push({ text: t("charts.signed.withoutPublishMonth", { count: series.plan_lines_without_publish_month }) });
  if (series.plan_lines_unlinked_excluded > 0)
    notes.push({ text: t("charts.signed.unlinkedExcluded", { count: series.plan_lines_unlinked_excluded }) });
  if (series.approved_without_signature > 0)
    notes.push({
      className: "finding",
      text: t("charts.signed.approvedWithoutSignature", { count: series.approved_without_signature }),
    });

  const drawn = series.heading.key !== "signed.empty" && months.length > 0;
  const noteList =
    notes.length > 0 ? (
      <ul className="chart-notes">
        {notes.map((note) => (
          <li key={note.text} className={note.className}>
            {note.text}
          </li>
        ))}
      </ul>
    ) : null;

  if (!drawn) {
    return (
      <figure className="signed-chart" data-testid="chart-signed">
        <h3 className="chart-title">{t("charts.signed.title")}</h3>
        <p className="chart-heading">{heading}</p>
        {noteList}
      </figure>
    );
  }

  const yMax = Math.max(1, ...months.flatMap((m) => [m.planned_cum, m.approved_cum, m.signed_cum]));
  const top = niceMax(yMax);
  const x = linearScale(0, months.length - 1, MARGIN_X, WIDTH - MARGIN_X, dir);
  const y = linearScale(0, top, BOTTOM, TOP, "ltr");
  const last = months[months.length - 1];
  const endX = x(months.length - 1);
  const offset = dir === "rtl" ? -6 : 6;
  const labelYs = spread(LINES.map((line) => y(last[line.cum]) + 4));
  const stride = Math.max(1, Math.ceil(months.length / 6));
  const yAxisX = dir === "rtl" ? WIDTH - MARGIN_X + 12 : MARGIN_X - 12;
  const yAnchor = textAnchor(dir, "end");

  const rows = months.map((m) => ({
    key: m.month,
    cells: [
      formatMonth(m.month, locale),
      ...[m.planned, m.approved, m.signed, m.planned_cum, m.approved_cum, m.signed_cum].map((v) =>
        formatNumber(v, locale),
      ),
    ],
  }));

  return (
    <figure className="signed-chart" data-testid="chart-signed" data-dir={dir}>
      <h3 className="chart-title">{t("charts.signed.title")}</h3>
      <p className="chart-heading">{heading}</p>
      <ul className="chart-legend" aria-hidden="true">
        {LINES.map((line) => (
          <li key={line.key} className={`legend-${line.key}`}>
            {t(`charts.signed.${line.key}`)}
          </li>
        ))}
      </ul>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={t("charts.signed.title")} data-dir={dir}>
        <defs>
          {(["approved", "signed"] as const).map((key) => (
            <linearGradient key={key} id={`signed-fill-${key}`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" className={`fill-stop-${key}`} stopOpacity="0.28" />
              <stop offset="100%" className={`fill-stop-${key}`} stopOpacity="0" />
            </linearGradient>
          ))}
        </defs>
        {gridValues(top).map((v) => (
          <g key={v}>
            <line className={v === 0 ? "axis" : "grid"} x1={MARGIN_X - 8} x2={WIDTH - MARGIN_X + 8} y1={y(v)} y2={y(v)} />
            <text className="tick" x={yAxisX} y={y(v) + 4} textAnchor={yAnchor}>
              {formatNumber(v, locale)}
            </text>
          </g>
        ))}
        {(["approved", "signed"] as const).map((key) => {
          const cum = key === "approved" ? "approved_cum" : "signed_cum";
          const points = months.map((m, i) => `${round(x(i))},${round(y(m[cum]))}`).join(" L");
          return (
            <path
              key={key}
              className={`area area-${key}`}
              fill={`url(#signed-fill-${key})`}
              d={`M${round(x(0))},${BOTTOM} L${points} L${round(endX)},${BOTTOM} Z`}
            />
          );
        })}
        {months.map((m, i) =>
          i % stride === 0 ? (
            <text key={m.month} className="tick" x={x(i)} y={BOTTOM + 18} textAnchor="middle">
              {formatMonth(m.month, locale)}
            </text>
          ) : null,
        )}
        {LINES.map((line) => (
          <polyline
            key={line.key}
            className={`line line-${line.key}`}
            data-series={line.key}
            strokeDasharray={line.key === "planned" ? "6 4" : undefined}
            points={months.map((m, i) => `${round(x(i))},${round(y(m[line.cum]))}`).join(" ")}
          />
        ))}
        {LINES.filter((line) => line.key !== "planned").map((line) =>
          months.map((m, i) => (
            <circle
              key={`${line.key}-${m.month}`}
              className={`dot dot-${line.key}`}
              cx={round(x(i))}
              cy={round(y(m[line.cum]))}
              r={3}
            />
          )),
        )}
        {LINES.map((line, i) => (
          <g key={line.key}>
            <text
              className="datum"
              data-row={last.month}
              x={endX + offset}
              y={labelYs[i]}
              textAnchor={textAnchor(dir, "start")}
            >
              {formatNumber(last[line.cum], locale)}
            </text>
            <text
              className="series-name"
              x={endX + offset}
              y={labelYs[i] + 11}
              textAnchor={textAnchor(dir, "start")}
            >
              {t(`charts.signed.${line.key}`)}
            </text>
          </g>
        ))}
      </svg>
      {noteList}
      <p className="unit-note">{t("charts.signed.unitNote")}</p>
      <DataTable
        id="signed-data"
        summary={t("charts.seeData")}
        caption={t("charts.signed.title")}
        columns={[
          t("charts.signed.columns.month"),
          t("charts.signed.columns.planned"),
          t("charts.signed.columns.approved"),
          t("charts.signed.columns.signed"),
          t("charts.signed.columns.plannedCum"),
          t("charts.signed.columns.approvedCum"),
          t("charts.signed.columns.signedCum"),
        ]}
        rows={rows}
      />
    </figure>
  );
}

/** Four even steps from zero to the top of the scale, whole numbers only. */
function gridValues(top: number): number[] {
  const step = top / 4;
  if (!Number.isInteger(step)) return [0, top];
  return [0, step, step * 2, step * 3, top];
}

function round(v: number): number {
  return Math.round(v * 100) / 100;
}
