import type { AppLocale } from "@/i18n/routing";
import { formatDate, formatNumber } from "@/lib/format";
import { NOT_SHOWN, formatRate, valuesOf, daysWithCells, type Unanswered } from "@/lib/dalila-insights";
import { InsightsGrid, NotShown, type Translate } from "./insights-grid";

type Props = { data: Unanswered; locale: AppLocale; t: Translate };

/** View 4: turns the guide could not answer, per day, with the rate only where both figures were released. */
export function InsightsUnanswered({ data, locale, t }: Props) {
  const n = (value: number) => formatNumber(value, locale);
  return (
    <section className="panel insights-view" data-testid="insights-unanswered" aria-labelledby="insights-un-title">
      <h2 id="insights-un-title">{t("unanswered.title")}</h2>
      <p className="register-lede">{t("unanswered.lede")}</p>
      {data.days.length === 0 ? (
        <p className="register-empty">{t("unanswered.empty")}</p>
      ) : (
        <div className="insights-scroll" data-testid="unanswered-days">
          <table className="insights-table">
            <thead>
              <tr>
                <th scope="col">{t("dayColumn")}</th>
                <th scope="col">{t("unanswered.unanswered")}</th>
                <th scope="col">{t("unanswered.turns")}</th>
                <th scope="col">{t("unanswered.rate")}</th>
              </tr>
            </thead>
            <tbody>
              {data.days.map((day) => {
                const rate = formatRate(day.rate, locale);
                return (
                  <tr key={day.day} data-row={day.day}>
                    <th scope="row">
                      <time dateTime={day.day}>{formatDate(day.day, locale)}</time>
                    </th>
                    <td>{day.unanswered === null ? <NotShown t={t} /> : n(day.unanswered)}</td>
                    <td>{day.turns === null ? <NotShown t={t} /> : n(day.turns)}</td>
                    <td data-testid="unanswered-rate">{rate === NOT_SHOWN ? <NotShown t={t} /> : rate}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {data.by_outcome.length > 0 && (
        <InsightsGrid
          testId="unanswered-outcomes"
          caption={t("unanswered.byOutcome")}
          days={daysWithCells(data.by_outcome)}
          values={valuesOf(data.by_outcome)}
          cells={data.by_outcome}
          rowLabel={(outcome) => t(`outcomes.${outcome}`)}
          locale={locale}
          t={t}
        />
      )}
      <p className="insights-foot">{t("unanswered.partial")}</p>
    </section>
  );
}
