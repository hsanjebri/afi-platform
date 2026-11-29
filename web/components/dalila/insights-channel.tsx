import type { AppLocale } from "@/i18n/routing";
import { formatDate, formatNumber } from "@/lib/format";
import { channelGrid, type ChannelView } from "@/lib/dalila-insights-phase-two";
import type { Translate } from "./insights-grid";
import { NotPublished } from "./insights-phase-two-parts";

type Props = { view: ChannelView; locale: AppLocale; t: Translate };

/** Channel mix: sessions per arrival channel and day. Only closed codes are shown, never a referrer or a campaign. */
export function InsightsChannel({ view, locale, t }: Props) {
  const grid = channelGrid(view.cells);
  return (
    <section className="panel insights-view" data-testid="insights-channel" aria-labelledby="insights-channel-title">
      <h2 id="insights-channel-title">{t("phaseTwo.channel.title")}</h2>
      <p className="register-lede">{t("phaseTwo.channel.lede")}</p>
      {view.status === "not_collected" ? (
        <p className="insights-notice" data-testid="channel-not-collected" role="note">
          {t("phaseTwo.notCollected")}
        </p>
      ) : grid.rows.length === 0 ? (
        <p className="register-empty" data-testid="channel-empty">
          {t("phaseTwo.channel.empty")}
        </p>
      ) : (
        <div className="insights-scroll">
          <table className="insights-table">
            <caption>{t("phaseTwo.channel.title")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("phaseTwo.channel.channel")}</th>
                {grid.days.map((day) => (
                  <th key={day} scope="col">
                    <time dateTime={day}>{formatDate(day, locale)}</time>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {grid.rows.map((row) => (
                <tr key={row.code} data-row={row.code}>
                  <th scope="row">{t(`phaseTwo.channel.codes.${row.code}`)}</th>
                  {row.cells.map((cell, col) => (
                    <td key={grid.days[col]}>
                      {cell === null ? <NotPublished t={t} /> : <span className="insights-count">{formatNumber(cell.n_sessions, locale)}</span>}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
