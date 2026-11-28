import { DataTable } from "@/components/rassed/data-table";
import type { AppLocale } from "@/i18n/routing";
import { linearScale, textAnchor, type Dir } from "@/lib/chart-scale";
import { formatMonth, formatNumber } from "@/lib/format";
import {
  dashboardHref,
  headingValues,
  type PlanGapRow,
  type PlanGapStep,
  type PlanGapStepKey,
  type PlanGaps,
} from "@/lib/rassed-dashboard";
import "./plan-gap-chart.css";

type Translate = (key: string, values?: Record<string, string | number>) => string;

type PlanGapChartProps = {
  planGaps: PlanGaps;
  /** The selected step (a page choice read from the URL). */
  step: PlanGapStepKey;
  locale: AppLocale;
  /** The page's current search parameters, kept on the step links. */
  current: URLSearchParams | Record<string, string | string[] | undefined>;
  /** Translator of the `charts` namespace. */
  t: Translate;
};

const WIDTH = 640;
const ROW_HEIGHT = 28;
const BAR_HEIGHT = 14;
const TOP = 22;
const PLOT_START = 120;
const PLOT_END = WIDTH - 90;

function gapText(monthsLate: number, locale: AppLocale, t: Translate): string {
  if (monthsLate > 0) return t("planGap.monthsLate", { months: monthsLate });
  return formatNumber(monthsLate, locale);
}

/** The plan-versus-actual chart for one step: a diverging bar per row around zero, late toward the reading end. */
export function PlanGapChart({ planGaps, step, locale, current, t }: PlanGapChartProps) {
  const dir: Dir = locale === "ar" ? "rtl" : "ltr";
  const selected: PlanGapStep | undefined = planGaps.steps.find((s) => s.step === step) ?? planGaps.steps[0];
  const headingText = selected
    ? t(`headings.${selected.heading.key}`, headingValues(selected.heading, locale, (key) => t(`steps.${key}`)))
    : "";

  const rows: PlanGapRow[] = selected?.rows ?? [];
  const barRows = rows.filter((row) => row.reason === null && row.months_late !== null);
  const reasonRows = rows.filter((row) => row.reason !== null);

  const maxAbs = Math.max(1, ...barRows.map((row) => Math.abs(row.months_late as number)));
  const scale = linearScale(-maxAbs, maxAbs, PLOT_START, PLOT_END, dir);
  const zeroX = scale(0);
  const lateSign = dir === "rtl" ? -1 : 1;
  const labelX = dir === "rtl" ? WIDTH - 6 : 6;
  const height = TOP + barRows.length * ROW_HEIGHT + 6;
  const titleId = "plan-gap-title";

  const reasonText = (row: PlanGapRow) => (row.reason ? t(`reasons.${row.reason}`) : "");
  const monthText = (month: string | null) => (month ? formatMonth(month, locale) : "—");

  const tableRows = rows.map((row) => ({
    key: String(row.n),
    cells: [
      String(row.n),
      monthText(row.planned_month),
      monthText(row.actual_month),
      row.months_late !== null && row.reason === null ? gapText(row.months_late, locale, t) : "—",
      reasonText(row),
    ],
  }));

  return (
    <figure className="plan-gap" data-testid="chart-plan-gap" dir={dir}>
      <figcaption>
        <strong>{t("planGap.title")}</strong>
        {selected && <span className="plan-gap-heading">{headingText}</span>}
      </figcaption>

      <nav className="plan-gap-steps" aria-label={t("planGap.stepSelector")}>
        <ul>
          {planGaps.steps.map((entry) => {
            const isSelected = selected !== undefined && entry.step === selected.step;
            return (
              <li key={entry.step}>
                <a
                  href={dashboardHref(locale, current, { step: entry.step })}
                  aria-current={isSelected ? "true" : undefined}
                >
                  {t(`steps.${entry.step}`)}
                </a>
              </li>
            );
          })}
        </ul>
      </nav>

      {barRows.length > 0 && (
        <svg
          className="plan-gap-svg"
          role="img"
          aria-labelledby={titleId}
          viewBox={`0 0 ${WIDTH} ${height}`}
          width="100%"
          preserveAspectRatio="xMidYMin meet"
        >
          <title id={titleId}>{`${t("planGap.title")} — ${headingText}`}</title>
          <desc>{t(`steps.${selected?.step ?? step}`)}</desc>
          <text
            className="tick"
            x={scale(-maxAbs)}
            y={12}
            textAnchor={textAnchor(dir, "start")}
          >
            {t("planGap.early")}
          </text>
          <text className="tick" x={scale(maxAbs)} y={12} textAnchor={textAnchor(dir, "end")}>
            {t("planGap.late")}
          </text>
          <line className="zero" x1={zeroX} x2={zeroX} y1={TOP - 4} y2={height - 2} />
          {barRows.map((row, index) => {
            const months = row.months_late as number;
            const y = TOP + index * ROW_HEIGHT;
            const end = scale(months);
            const late = months >= 0;
            const outward = late ? lateSign : -lateSign;
            const kind = months > 0 ? "late" : months < 0 ? "early" : "on-time";
            return (
              <g key={row.n} data-row={String(row.n)}>
                <text
                  className="tick row-label"
                  x={labelX}
                  y={y + BAR_HEIGHT - 2}
                  textAnchor={textAnchor(dir, "start")}
                >
                  {`${t("planGap.columns.n")} ${row.n}`}
                </text>
                <rect
                  className={`bar bar-${kind}`}
                  data-row={String(row.n)}
                  x={Math.min(zeroX, end)}
                  y={y}
                  width={Math.max(1, Math.abs(end - zeroX))}
                  height={BAR_HEIGHT}
                />
                <text
                  className="datum"
                  data-row={String(row.n)}
                  x={end + outward * 6}
                  y={y + BAR_HEIGHT - 2}
                  textAnchor={textAnchor(dir, late ? "start" : "end")}
                >
                  {gapText(months, locale, t)}
                </text>
              </g>
            );
          })}
        </svg>
      )}

      {reasonRows.length > 0 && (
        <ul className="plan-gap-reasons" data-testid="plan-gap-reasons">
          {reasonRows.map((row) => (
            <li key={row.n} data-row={String(row.n)}>
              {`${t("planGap.columns.n")} ${row.n} : ${reasonText(row)}`}
            </li>
          ))}
        </ul>
      )}

      {selected && (selected.missing_planned > 0 || selected.missing_actual > 0 || selected.overdue_not_started > 0) && (
        <ul className="plan-gap-notes">
          {selected.missing_planned > 0 && (
            <li>{t("planGap.missingPlanned", { count: selected.missing_planned })}</li>
          )}
          {selected.missing_actual > 0 && <li>{t("planGap.missingActual", { count: selected.missing_actual })}</li>}
          {selected.overdue_not_started > 0 && (
            <li>{t("planGap.overdueNotStarted", { count: selected.overdue_not_started })}</li>
          )}
        </ul>
      )}

      <DataTable
        id="plan-gap-data"
        summary={t("seeData")}
        caption={t("planGap.title")}
        columns={[
          t("planGap.columns.n"),
          t("planGap.columns.planned"),
          t("planGap.columns.actual"),
          t("planGap.columns.gap"),
          t("planGap.columns.reason"),
        ]}
        rows={tableRows}
      />
    </figure>
  );
}
