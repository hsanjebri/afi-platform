import type { AppLocale } from "@/i18n/routing";
import { linearScale, niceMax, textAnchor, type Dir } from "@/lib/chart-scale";
import { formatDate, formatNumber } from "@/lib/format";
import { headingValues } from "@/lib/rassed-dashboard";
import type { CommitteeLoad, CommitteeStatus, LoadPlan } from "@/lib/rassed-phase-two";

import { ChartBadges } from "./chart-badges";
import { DataTable } from "./data-table";
import "./phase-two.css";

type Translate = (key: string, values?: Record<string, string | number>) => string;

type Props = {
  load: CommitteeLoad | null;
  status: CommitteeStatus;
  plan: LoadPlan;
  /** Where each plan's link points; the page decides, the chart only draws. */
  hrefs: Record<LoadPlan, string>;
  locale: AppLocale;
  t: Translate;
};

const WIDTH = 640;
const HEIGHT = 280;
const MARGIN_X = 56;
const TOP = 20;
const BOTTOM = HEIGHT - 40;

const round = (v: number) => Math.round(v * 100) / 100;

export function CommitteeLoadChart({ load, status, plan, hrefs, locale, t }: Props) {
  const dir: Dir = locale === "ar" ? "rtl" : "ltr";
  const title = <h3 className="chart-title">{t("charts.phaseTwo.committee.title")}</h3>;
  if (load === null) {
    return (
      <figure className="phase-two-chart" data-testid="chart-committee" data-status={status}>
        {title}
        <p className="chart-heading">
          {t(status === "restricted" ? "charts.phaseTwo.committee.restricted" : "charts.phaseTwo.committee.unavailable")}
        </p>
      </figure>
    );
  }
  const heading = t(`charts.headings.${load.heading.key}`, headingValues(load.heading, locale, (s) => s));
  const comparisonMissing = load.current_practice.length === 0;
  const shown = plan === "current_practice" ? load.current_practice : load.optimised;
  const toggle = (
    <nav className="toggle" aria-label={t("charts.phaseTwo.committee.plan")}>
      {(["optimised", "current_practice"] as const).map((key) => {
        const label = t(key === "optimised" ? "charts.phaseTwo.committee.optimised" : "charts.phaseTwo.committee.currentPractice");
        if (key === "current_practice" && comparisonMissing)
          return (
            <span key={key} aria-disabled="true">
              {label}
            </span>
          );
        return (
          <a key={key} href={hrefs[key]} aria-current={plan === key ? "true" : undefined} data-plan={key}>
            {label}
          </a>
        );
      })}
    </nav>
  );
  const head = (
    <>
      {title}
      <ChartBadges badge={t("charts.phaseTwo.committee.badge")} tone="sample" filtersApply={load.filters_apply} t={t} />
      <p className="chart-heading">{heading}</p>
      {toggle}
    </>
  );
  const notes = (
    <>
      {comparisonMissing ? <p className="unit-note">{t("charts.phaseTwo.committee.noComparison")}</p> : null}
      <p className="unit-note">{load.assumption}</p>
    </>
  );
  if (shown.length === 0) {
    return (
      <figure className="phase-two-chart" data-testid="chart-committee" data-plan={plan}>
        {head}
        {notes}
      </figure>
    );
  }

  const top = niceMax(Math.max(1, ...shown.flatMap((p) => [p.used, p.capacity])));
  const band = (WIDTH - 2 * MARGIN_X) / shown.length;
  const x0 = linearScale(0, shown.length, MARGIN_X, WIDTH - MARGIN_X, dir);
  const y = linearScale(0, top, BOTTOM, TOP, "ltr");
  const barWidth = Math.min(40, band * 0.6);
  const stride = Math.max(1, Math.ceil(shown.length / 6));
  const yAxisX = dir === "rtl" ? WIDTH - MARGIN_X + 10 : MARGIN_X - 10;
  // stepAfter: each session holds its capacity across its band; a change of capacity is a vertical step.
  const steps = shown.flatMap((p, i) => [`${round(x0(i))},${round(y(p.capacity))}`, `${round(x0(i + 1))},${round(y(p.capacity))}`]);
  const kindLabel = (kind: string) => t(`charts.phaseTwo.committee.kinds.${kind}`);
  const rows = shown.map((p, i) => ({
    key: `${p.date}-${p.kind}-${i}`,
    cells: [
      formatDate(p.date, locale),
      kindLabel(p.kind),
      formatNumber(p.used, locale),
      formatNumber(p.capacity, locale),
      t(p.full ? "charts.phaseTwo.yes" : "charts.phaseTwo.no"),
    ],
  }));

  return (
    <figure className="phase-two-chart" data-testid="chart-committee" data-plan={plan} data-dir={dir}>
      {head}
      <ul className="legend" aria-hidden="true">
        <li>{t("charts.phaseTwo.committee.used")}</li>
        <li>{t("charts.phaseTwo.committee.capacity")}</li>
        <li>{t("charts.phaseTwo.committee.fullSession")}</li>
      </ul>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={t("charts.phaseTwo.committee.title")} data-dir={dir}>
        {[0, top / 2, top].map((v) => (
          <g key={v}>
            <line className={v === 0 ? "axis" : "grid"} x1={MARGIN_X - 8} x2={WIDTH - MARGIN_X + 8} y1={y(v)} y2={y(v)} />
            <text className="tick" x={yAxisX} y={y(v) + 4} textAnchor={textAnchor(dir, "end")}>
              {formatNumber(v, locale)}
            </text>
          </g>
        ))}
        {shown.map((p, i) => {
          const centre = (x0(i) + x0(i + 1)) / 2;
          return (
            <g key={`${p.date}-${p.kind}-${i}`}>
              <rect
                className={`bar-used${p.full ? " full" : ""}`}
                data-used={p.used}
                data-full={p.full ? "true" : "false"}
                x={round(centre - barWidth / 2)}
                y={round(y(p.used))}
                width={round(barWidth)}
                height={round(BOTTOM - y(p.used))}
              />
              <text className="datum" data-row={`${p.date}-${p.kind}-${i}`} x={round(centre)} y={round(y(p.used) - 4)} textAnchor="middle">
                {formatNumber(p.used, locale)}
              </text>
              {i % stride === 0 ? (
                <text className="tick" x={round(centre)} y={BOTTOM + 18} textAnchor="middle">
                  {formatDate(p.date, locale)}
                </text>
              ) : null}
            </g>
          );
        })}
        <polyline className="line line-capacity" data-series="capacity" points={steps.join(" ")} />
      </svg>
      {notes}
      <p className="unit-note">{t("charts.phaseTwo.committee.unitNote")}</p>
      <DataTable
        id="committee-data"
        summary={t("charts.seeData")}
        caption={t("charts.phaseTwo.committee.title")}
        columns={[
          t("charts.phaseTwo.committee.columns.date"),
          t("charts.phaseTwo.committee.columns.kind"),
          t("charts.phaseTwo.committee.columns.used"),
          t("charts.phaseTwo.committee.columns.capacity"),
          t("charts.phaseTwo.committee.columns.full"),
        ]}
        rows={rows}
      />
    </figure>
  );
}
