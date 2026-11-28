import { DataTable } from "@/components/rassed/data-table";
import type { AppLocale } from "@/i18n/routing";
import { linearScale, niceMax, textAnchor, type Dir } from "@/lib/chart-scale";
import { formatNumber } from "@/lib/format";
import { headingValues, type HeadingKey, type StepDuration, type StepDurations } from "@/lib/rassed-dashboard";

import "./durations-chart.css";

type Translate = (key: string, values?: Record<string, number | string>) => string;

type DurationsChartProps = {
  durations: StepDurations;
  locale: AppLocale;
  t: Translate; // a next-intl translator for the `charts` namespace
};

const WIDTH = 640;
const LABEL_WIDTH = 160;
const COUNT_WIDTH = 56;
const ROW_HEIGHT = 36;
const TOP = 8;
const BAR_HEIGHT = 14;
const DOT_RADIUS = 4;

export function DurationsChart({ durations, locale, t }: DurationsChartProps) {
  const dir: Dir = locale === "ar" ? "rtl" : "ltr";
  const num = (value: number) => formatNumber(value, locale);
  const dash = "—";
  const optional = (value: number | null) => (value === null ? dash : num(value));
  const stepLabel = (step: string) => t(`steps.${step}`);

  const headingKey = durations.heading.key as HeadingKey;
  const heading = t(`headings.${headingKey}`, headingValues(durations.heading, locale, stepLabel));

  const plotLeft = dir === "ltr" ? LABEL_WIDTH + 10 : COUNT_WIDTH + 4;
  const plotRight = dir === "ltr" ? WIDTH - COUNT_WIDTH - 4 : WIDTH - LABEL_WIDTH - 10;
  const labelX = dir === "ltr" ? 0 : WIDTH;
  const countX = dir === "ltr" ? WIDTH : 0;

  const highest = Math.max(
    1,
    ...durations.steps.map((s) => (s.thin ? Math.max(0, ...s.values) : (s.max ?? 0))),
  );
  const axisMax = niceMax(highest);
  const x = linearScale(0, axisMax, plotLeft, plotRight, dir);

  const height = TOP + durations.steps.length * ROW_HEIGHT + 24;
  const axisY = TOP + durations.steps.length * ROW_HEIGHT + 14;

  const columns = ["step", "cases", "min", "p25", "median", "p75", "max", "values"].map((c) =>
    t(`durations.columns.${c}`),
  );
  const rows = durations.steps.map((s) => ({
    key: s.step,
    cells: [
      stepLabel(s.step),
      num(s.cases),
      optional(s.min),
      optional(s.p25),
      optional(s.median),
      optional(s.p75),
      optional(s.max),
      s.thin && s.values.length > 0 ? s.values.map(num).join(", ") : dash,
    ],
  }));

  return (
    <figure className="durations-chart" data-testid="chart-durations">
      <figcaption>
        <strong>{t("durations.title")}</strong>
        <span className="durations-heading">{heading}</span>
        <span className="durations-case">{t("durations.caption")}</span>
      </figcaption>
      <svg
        viewBox={`0 0 ${WIDTH} ${height}`}
        role="img"
        aria-labelledby="durations-chart-title durations-chart-desc"
      >
        <title id="durations-chart-title">{t("durations.title")}</title>
        <desc id="durations-chart-desc">{heading}</desc>
        {quarterTicks(axisMax).map((tick) => (
          <line key={tick} className="grid" x1={x(tick)} x2={x(tick)} y1={TOP} y2={axisY - 12} />
        ))}
        {durations.steps.map((s, index) => (
          <StepRow
            key={s.step}
            step={s}
            label={stepLabel(s.step)}
            count={num(s.cases)}
            range={
              !s.thin && s.min !== null && s.max !== null
                ? t("durations.range", { min: num(s.min), max: num(s.max) })
                : null
            }
            y={TOP + index * ROW_HEIGHT + ROW_HEIGHT / 2}
            x={x}
            dir={dir}
            labelX={labelX}
            countX={countX}
          />
        ))}
        {quarterTicks(axisMax).map((tick) => (
          <text key={tick} className="tick" x={x(tick)} y={axisY} textAnchor="middle">
            {num(tick)}
          </text>
        ))}
      </svg>
      {durations.anomalies.length > 0 ? (
        <div className="durations-anomalies">
          <p>{t("durations.anomalies")}</p>
          <ul>
            {durations.anomalies.map((a, index) => (
              <li key={index} data-testid="duration-anomaly">
                {num(a.n)} · {stepLabel(a.step)} · {num(a.days)}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <DataTable
        id="durations-data"
        summary={t("seeData")}
        caption={t("durations.caption")}
        columns={columns}
        rows={rows}
      />
    </figure>
  );
}

/** Zero, the quarters and the top of the axis when they fall on whole days; else only the ends. */
function quarterTicks(axisMax: number): number[] {
  const step = axisMax / 4;
  return Number.isInteger(step) ? [0, step, step * 2, step * 3, axisMax] : [0, axisMax];
}

type StepRowProps = {
  step: StepDuration;
  label: string;
  count: string;
  range: string | null;
  y: number;
  x: (value: number) => number;
  dir: Dir;
  labelX: number;
  countX: number;
};

function StepRow({ step, label, count, range, y, x, dir, labelX, countX }: StepRowProps) {
  const hasQuartiles = !step.thin && step.cases > 0 && step.p25 !== null && step.p75 !== null;
  return (
    <g className="duration-row" data-step={step.step}>
      {range ? <title>{range}</title> : null}
      <text className="label" x={labelX} y={y} dy="0.32em" textAnchor={textAnchor(dir, "start")}>
        {label}
      </text>
      <text className="datum" data-row={step.step} x={countX} y={y} dy="0.32em" textAnchor={textAnchor(dir, "end")}>
        {count}
      </text>
      {step.thin
        ? step.values.map((value, index) => (
            <circle key={index} className="dot" cx={x(value)} cy={y} r={DOT_RADIUS} />
          ))
        : null}
      {hasQuartiles && step.min !== null && step.max !== null && step.median !== null ? (
        <>
          <line className="whisker" x1={x(step.min)} x2={x(step.max)} y1={y} y2={y} />
          <line className="whisker-cap" x1={x(step.min)} x2={x(step.min)} y1={y - 5} y2={y + 5} />
          <line className="whisker-cap" x1={x(step.max)} x2={x(step.max)} y1={y - 5} y2={y + 5} />
          <rect
            className="range"
            x={Math.min(x(step.p25!), x(step.p75!))}
            y={y - BAR_HEIGHT / 2}
            width={Math.max(1, Math.abs(x(step.p75!) - x(step.p25!)))}
            height={BAR_HEIGHT}
          />
          <line className="median" x1={x(step.median)} x2={x(step.median)} y1={y - 9} y2={y + 9} />
        </>
      ) : null}
    </g>
  );
}
