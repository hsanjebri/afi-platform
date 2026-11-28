import type { ReactNode } from "react";

import { DataTable, type DataTableRow } from "@/components/rassed/data-table";
import type { AppLocale } from "@/i18n/routing";
import { addDays, dayScale, monthTicks, spanRect, textAnchor, type Dir } from "@/lib/chart-scale";
import { formatDate, formatNumber, intlLocale } from "@/lib/format";
import {
  headingValues,
  type OfferTimeline as OfferTimelineSeries,
  type RiskAccess,
  type SimulationSnapshot,
  type TimelineRow,
  type UndatedLot,
} from "@/lib/rassed-dashboard";

import "./offer-timeline.css";

type Translate = (key: string, values?: Record<string, number | string>) => string;

type OfferTimelineProps = {
  series: OfferTimelineSeries;
  simulation: SimulationSnapshot | null;
  riskAccess: RiskAccess;
  locale: AppLocale;
  t: Translate;
};

const WIDTH = 800;
const LABEL_WIDTH = 96;
const PAD = 12;
const AXIS_HEIGHT = 26;
const ROW_HEIGHT = 24;
const BAR_HEIGHT = 10;
const MAX_TICKS = 14;
const DASH = "—";

function lotLabel(lot: { n: number; lot_index: number | null }): string {
  return lot.lot_index === null ? `${lot.n}` : `${lot.n}-${lot.lot_index}`;
}

function lotCell(lot: { n: number; lot_index: number | null; reference: string | null }): string {
  return lot.reference ? `${lotLabel(lot)} ${lot.reference}` : lotLabel(lot);
}

function thin<T>(items: T[], max: number): T[] {
  if (items.length <= max) return items;
  const every = Math.ceil(items.length / max);
  return items.filter((_, index) => index % every === 0);
}

function earliest(a: string, b: string): string {
  return a <= b ? a : b;
}

function latest(a: string, b: string): string {
  return a >= b ? a : b;
}

export function OfferTimeline({ series, simulation, riskAccess, locale, t }: OfferTimelineProps) {
  const dir: Dir = locale === "ar" ? "rtl" : "ltr";
  const full = riskAccess === "full";
  const { rows, undated } = series;
  const heading = t(
    `headings.${series.heading.key}`,
    headingValues(series.heading, locale, (step) => t(`steps.${step}`)),
  );
  const simulated = t("simulated");

  const columns = [
    t("timeline.columns.lot"),
    t("timeline.columns.opening"),
    t("timeline.columns.j120"),
    t("timeline.columns.daysLeft"),
    t("timeline.columns.overrunDays"),
    ...(full
      ? [
          `${t("timeline.columns.p10")} (${simulated})`,
          `${t("timeline.columns.p50")} (${simulated})`,
          `${t("timeline.columns.p90")} (${simulated})`,
          `${t("timeline.columns.risk")} (${simulated})`,
        ]
      : []),
    t("timeline.columns.reason"),
  ];

  const remark = (row: TimelineRow): string => {
    if (row.risk_status === "simulation_failed") {
      return `${t("reasons.simulation_failed")}, ${t("riskNotComputed")}`;
    }
    return row.expired ? t("timeline.expiredTag") : DASH;
  };

  const datedRows: DataTableRow[] = rows.map((row) => ({
    key: row.lot_id,
    cells: [
      lotCell(row),
      formatDate(row.opening, locale),
      formatDate(row.j120, locale),
      row.days_left >= 0 ? formatNumber(row.days_left, locale) : DASH,
      row.overrun_days > 0 ? formatNumber(row.overrun_days, locale) : DASH,
      ...(full
        ? [
            row.band ? formatDate(row.band.p10, locale) : DASH,
            row.band ? formatDate(row.band.p50, locale) : DASH,
            row.band ? formatDate(row.band.p90, locale) : DASH,
            row.risk_display ?? DASH,
          ]
        : []),
      remark(row),
    ],
  }));
  const undatedReason = (lot: UndatedLot) => `${t(`reasons.${lot.reason}`)}, ${t("riskNotComputed")}`;
  const undatedRows: DataTableRow[] = undated.map((lot) => ({
    key: lot.lot_id,
    cells: [
      lotCell(lot),
      DASH,
      DASH,
      DASH,
      DASH,
      ...(full ? [DASH, DASH, DASH, DASH] : []),
      undatedReason(lot),
    ],
  }));

  let chart: ReactNode = null;
  if (rows.length > 0) {
    const plotStart = dir === "rtl" ? PAD : LABEL_WIDTH;
    const plotEnd = dir === "rtl" ? WIDTH - LABEL_WIDTH : WIDTH - PAD;
    const labelX = dir === "rtl" ? WIDTH - PAD : PAD;
    const domainStart = earliest(series.domain_start ?? series.today, series.today);
    const domainEnd = latest(series.domain_end ?? series.today, series.today);
    const scale = dayScale(domainStart, domainEnd, plotStart, plotEnd, dir);
    const height = AXIS_HEIGHT + rows.length * ROW_HEIGHT;
    const ticks = thin(monthTicks(domainStart, domainEnd), MAX_TICKS);
    const tickFormat = new Intl.DateTimeFormat(intlLocale(locale), {
      month: "short",
      year: "2-digit",
      timeZone: "UTC",
    });
    const today = spanRect({ start: series.today, end: series.today }, scale);
    const todayX = today.x + today.width / 2;
    const labelAnchor = textAnchor(dir, "start");

    chart = (
      <div className="tl-rows">
        <svg
          className="tl-svg"
          role="img"
          aria-labelledby="timeline-title"
          viewBox={`0 0 ${WIDTH} ${height}`}
          width={WIDTH}
          height={height}
          direction="ltr"
          data-dir={dir}
        >
          <title id="timeline-title">{t("timeline.title")}</title>
          <desc>{heading}</desc>
          <defs>
            <pattern id="timeline-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <rect width="6" height="6" className="tl-hatch-ground" />
              <line x1="0" y1="0" x2="0" y2="6" className="tl-hatch-line" />
            </pattern>
          </defs>
          {ticks.map((iso) => {
            const x = scale(iso);
            return (
              <g key={iso}>
                <line className="tl-grid" x1={x} x2={x} y1={AXIS_HEIGHT - 4} y2={height} />
                <text className="tick" x={x} y={AXIS_HEIGHT - 8} textAnchor="middle">
                  {tickFormat.format(new Date(`${iso}T00:00:00Z`))}
                </text>
              </g>
            );
          })}
          {rows.map((row, index) => {
            const top = AXIS_HEIGHT + index * ROW_HEIGHT;
            const barY = top + (ROW_HEIGHT - BAR_HEIGHT) / 2;
            const bar = spanRect({ start: row.opening, end: row.j120 }, scale);
            const showBand = full && !row.expired && row.band !== null;
            const before = showBand && row.band!.before_j120 ? spanRect(row.band!.before_j120, scale) : null;
            const after = showBand && row.band!.after_j120 ? spanRect(row.band!.after_j120, scale) : null;
            const p50 = showBand ? spanRect({ start: row.band!.p50, end: row.band!.p50 }, scale) : null;
            const overrun =
              row.expired && row.overrun_days > 0
                ? spanRect({ start: addDays(row.j120, 1), end: series.today }, scale)
                : null;
            const overrunEnd = overrun
              ? dir === "rtl"
                ? overrun.x - 4
                : overrun.x + overrun.width + 4
              : 0;
            return (
              <g key={row.lot_id} data-row={row.lot_id}>
                <text className="tl-label" x={labelX} y={top + ROW_HEIGHT / 2 + 4} textAnchor={labelAnchor}>
                  {lotLabel(row)}
                </text>
                <rect
                  className="tl-bar"
                  data-testid={`bar-${row.lot_id}`}
                  x={bar.x}
                  y={barY}
                  width={bar.width}
                  height={BAR_HEIGHT}
                />
                {before && (
                  <rect
                    className="tl-band"
                    data-testid={`band-before-${row.lot_id}`}
                    x={before.x}
                    y={barY - 3}
                    width={before.width}
                    height={BAR_HEIGHT + 6}
                  />
                )}
                {after && (
                  <rect
                    className="tl-band-after"
                    data-testid={`band-after-${row.lot_id}`}
                    x={after.x}
                    y={barY - 3}
                    width={after.width}
                    height={BAR_HEIGHT + 6}
                    fill="url(#timeline-hatch)"
                  />
                )}
                {p50 && (
                  <line
                    className="tl-p50"
                    data-testid={`p50-${row.lot_id}`}
                    x1={p50.x + p50.width / 2}
                    x2={p50.x + p50.width / 2}
                    y1={barY - 5}
                    y2={barY + BAR_HEIGHT + 5}
                  />
                )}
                {overrun && (
                  <>
                    <rect
                      className="tl-overrun"
                      data-testid={`overrun-bar-${row.lot_id}`}
                      x={overrun.x}
                      y={barY}
                      width={overrun.width}
                      height={BAR_HEIGHT}
                      fill="url(#timeline-hatch)"
                    />
                    <text
                      className="datum"
                      data-row={row.lot_id}
                      data-testid={`overrun-${row.lot_id}`}
                      x={overrunEnd}
                      y={top + ROW_HEIGHT / 2 + 4}
                      textAnchor={textAnchor(dir, "start")}
                    >
                      {t("timeline.overrun", { days: row.overrun_days })}
                    </text>
                  </>
                )}
              </g>
            );
          })}
          <line className="tl-today" data-testid="timeline-today" x1={todayX} x2={todayX} y1={AXIS_HEIGHT - 4} y2={height} />
        </svg>
      </div>
    );
  }

  return (
    <figure className="timeline" data-testid="chart-timeline">
      <figcaption>{heading}</figcaption>
      {chart}
      {rows.length > 0 &&
        (full ? (
          <ul className="tl-legend">
            <li>
              <span className="tl-key tl-key-bar" aria-hidden="true" />
              {t("timeline.opening")} → {t("timeline.j120")}
            </li>
            <li>
              <span className="tl-key tl-key-band" aria-hidden="true" />
              {t("timeline.band")}
            </li>
            <li>
              <span className="tl-key tl-key-after" aria-hidden="true" />
              {t("timeline.bandAfter")}
            </li>
            <li>
              <span className="tl-key tl-key-overrun" aria-hidden="true" />
              {t("timeline.expiredTag")}
            </li>
            <li>
              <span className="tl-key tl-key-today" aria-hidden="true" />
              {t("timeline.today")}
            </li>
            <li className="tl-simulated">{simulated}</li>
          </ul>
        ) : (
          <p className="tl-restricted" data-testid="timeline-restricted">
            {t("restricted")}
          </p>
        ))}
      {simulation && full && (
        <p className="tl-snapshot">
          {t("snapshot", {
            date: formatDate(simulation.as_of, locale),
            seed: `${simulation.seed}`,
            draws: formatNumber(simulation.n_runs, locale),
          })}
        </p>
      )}
      {undated.length > 0 && (
        <section className="tl-undated">
          <h4>{t("timeline.undatedTitle")}</h4>
          <ul>
            {undated.map((lot) => (
              <li key={lot.lot_id}>
                {lotCell(lot)}: {undatedReason(lot)}
              </li>
            ))}
          </ul>
        </section>
      )}
      {(rows.length > 0 || undated.length > 0) && (
        <DataTable
          id="timeline-data"
          summary={t("seeData")}
          caption={t("timeline.caption")}
          columns={columns}
          rows={[...datedRows, ...undatedRows]}
        />
      )}
    </figure>
  );
}
