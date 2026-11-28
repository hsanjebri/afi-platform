import Link from "next/link";
import type { AppLocale } from "@/i18n/routing";
import { dialArc, dialPoint, type Dir } from "@/lib/chart-scale";
import { formatDate, formatNumber } from "@/lib/format";
import {
  headingValues,
  type RiskAccess,
  type Watchlist as WatchlistData,
  type WatchRow,
} from "@/lib/rassed-dashboard";
import { blockingText } from "@/lib/watch-blocking";
import { offersSaveLink } from "@/lib/save";

import { DataTable, type DataTableRow } from "./data-table";
import "./watchlist.css";

// A translator on the root of the catalogue: t("charts.watchlist.title", values).
type Translator = (key: string, values?: Record<string, number | string>) => string;

type WatchlistProps = { watchlist: WatchlistData; locale: AppLocale; t: Translator; riskAccess: RiskAccess };

const SIZE = 44;
const CX = 22;
const CY = 28;
const RADIUS = 18;

function lotLabel(row: { n: number; lot_index: number | null; reference: string | null }): string {
  const lot = row.lot_index === null ? `${row.n}` : `${row.n}-${row.lot_index}`;
  return row.reference ? `${lot} ${row.reference}` : lot;
}

function riskText(row: WatchRow, t: Translator): string {
  if (row.risk_status === "restricted") return "";
  if (row.risk_status === "computed" || row.risk_status === "expired") {
    return row.risk_display ? `${row.risk_display} (${t("charts.simulated")})` : "";
  }
  if (row.risk_status === "simulation_failed") {
    return `${t("charts.riskNotComputed")}, ${t("charts.reasons.simulation_failed")}`;
  }
  return row.risk_display ?? "";
}

function Dial({ row, dir, locale, t }: { row: WatchRow; dir: Dir; locale: AppLocale; t: Translator }) {
  const expired = row.band === "expired";
  const days = expired ? row.overrun_days : row.days_left;
  const status = expired
    ? t("charts.watchlist.overdueBy", { days: formatNumber(days, locale) })
    : t("charts.watchlist.daysLeft", { days: formatNumber(days, locale) });
  const label = `${t("charts.watchlist.dialLabel", {
    elapsed: formatNumber(row.elapsed_days, locale),
    window: formatNumber(row.window_days, locale),
  })}, ${status}`;
  return (
    <svg
      className={`dial dial-${row.band}`}
      width={SIZE}
      height={SIZE}
      viewBox={`0 0 ${SIZE} ${SIZE}`}
      role="img"
      aria-label={label}
      data-dir={dir}
    >
      <path className="dial-track" d={dialArc(1, dir, CX, CY, RADIUS)} />
      <path className="dial-arc" d={dialArc(row.dial_fraction, dir, CX, CY, RADIUS)} />
      {row.milestones.map((mark) => {
        if (mark.fraction === null) return null;
        const inner = dialPoint(mark.fraction, dir, CX, CY, RADIUS - 4);
        const outer = dialPoint(mark.fraction, dir, CX, CY, RADIUS + 3);
        return (
          <line
            key={mark.key}
            className="dial-tick"
            data-mark={mark.key}
            x1={inner.x}
            y1={inner.y}
            x2={outer.x}
            y2={outer.y}
          />
        );
      })}
      <text className="datum" data-row={row.lot_id} x={CX} y={SIZE - 3} textAnchor="middle">
        {formatNumber(days, locale)}
      </text>
    </svg>
  );
}

export function Watchlist({ watchlist, locale, t, riskAccess }: WatchlistProps) {
  const dir: Dir = locale === "ar" ? "rtl" : "ltr";
  const heading = t(
    `charts.headings.${watchlist.heading.key}`,
    headingValues(watchlist.heading, locale, (step) => t(`charts.steps.${step}`)),
  );
  const restricted = watchlist.rows.some((row) => row.risk_status === "restricted");

  const tableRows: DataTableRow[] = [
    ...watchlist.rows.map((row) => ({
      key: row.lot_id,
      cells: [
        lotLabel(row),
        formatDate(row.opening, locale),
        formatDate(row.j120, locale),
        formatNumber(row.days_left, locale),
        formatNumber(row.overrun_days, locale),
        t(`charts.watchlist.bands.${row.band}`),
        riskText(row, t),
        blockingText(row, riskAccess, t),
        "",
      ],
    })),
    ...watchlist.undated.map((lot) => ({
      key: lot.lot_id,
      cells: [lotLabel(lot), "", "", "", "", "", "", "", t(`charts.reasons.${lot.reason}`)],
    })),
  ];
  const columns = ["lot", "opening", "j120", "daysLeft", "overrunDays", "band", "risk", "blocking", "reason"].map((key) =>
    t(`charts.watchlist.columns.${key}`),
  );

  return (
    <section className="watchlist" data-testid="watchlist" dir={dir} aria-labelledby="watchlist-title">
      <h2 id="watchlist-title">{t("charts.watchlist.title")}</h2>
      <p className="watchlist-heading">{heading}</p>
      {restricted ? <p className="watchlist-restricted">{t("charts.restricted")}</p> : null}
      {watchlist.rows.length > 0 ? (
        <ul className="watchlist-rows">
          {watchlist.rows.map((row) => (
            <li key={row.lot_id} className={`watch-row watch-${row.band}`} data-row={row.lot_id}>
              <Dial row={row} dir={dir} locale={locale} t={t} />
              <div className="watch-body">
                <span className="watch-lot">
                  <Link href={`/${locale}/rassed/ao/${row.n}`}>{lotLabel(row)}</Link>
                </span>
                <span className="watch-band">{t(`charts.watchlist.bands.${row.band}`)}</span>
                <span className="watch-days">
                  {row.band === "expired"
                    ? t("charts.watchlist.overdueBy", { days: formatNumber(row.overrun_days, locale) })
                    : t("charts.watchlist.daysLeft", { days: formatNumber(row.days_left, locale) })}
                </span>
                <span className="watch-next">
                  {row.next_milestone && row.next_milestone.date
                    ? t("charts.watchlist.nextMilestone", { date: formatDate(row.next_milestone.date, locale) })
                    : null}
                </span>
                {row.milestones.some((mark) => mark.fraction === null) ? (
                  <span className="watch-unknown">
                    {row.milestones
                      .filter((mark) => mark.fraction === null)
                      .map((mark) => `${mark.key.toUpperCase().replace("_MINUS_", "-")} : ${t("charts.unknown")}`)
                      .join(" ; ")}
                  </span>
                ) : null}
                {riskText(row, t) ? <span className="watch-risk">{riskText(row, t)}</span> : null}
                {blockingText(row, riskAccess, t) ? (
                  <span className="watch-step">{blockingText(row, riskAccess, t)}</span>
                ) : null}
                {offersSaveLink(row) ? (
                  <Link href={`/${locale}/rassed/sauver/${row.n}`} className="risk-save">
                    {t("save.link")}
                  </Link>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      ) : null}
      {watchlist.undated.length > 0 ? (
        <div className="watchlist-undated">
          <h3>{t("charts.watchlist.undatedTitle")}</h3>
          <ul>
            {watchlist.undated.map((lot) => (
              <li key={lot.lot_id} data-undated={lot.lot_id}>
                {lotLabel(lot)}: {t(`charts.reasons.${lot.reason}`)}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <p className="watchlist-footer">
        {t("charts.watchlist.footer", {
          shown: formatNumber(watchlist.shown, locale),
          total: formatNumber(watchlist.total, locale),
        })}
      </p>
      <DataTable
        id="watchlist-data"
        summary={t("charts.seeData")}
        caption={t("charts.watchlist.title")}
        columns={columns}
        rows={tableRows}
      />
    </section>
  );
}
