import type { AppLocale } from "@/i18n/routing";
import { formatDate, formatNumber } from "@/lib/format";
import { formatContinuation, journeyGrid, type JourneyStep } from "@/lib/dalila-insights-phase-two";
import type { Translate } from "./insights-grid";
import { NotPublished } from "./insights-phase-two-parts";

type Props = { cells: readonly JourneyStep[]; locale: AppLocale; t: Translate };

/** Journey: sessions that reached each step, per day, with the platform's continuation from the previous step. */
export function InsightsJourney({ cells, locale, t }: Props) {
  const grid = journeyGrid(cells);
  return (
    <section className="panel insights-view" data-testid="insights-journey" aria-labelledby="insights-journey-title">
      <h2 id="insights-journey-title">{t("phaseTwo.journey.title")}</h2>
      <p className="register-lede">{t("phaseTwo.journey.lede")}</p>
      {grid.rows.length === 0 ? (
        <p className="register-empty" data-testid="journey-empty">
          {t("phaseTwo.journey.empty")}
        </p>
      ) : (
        <div className="insights-scroll">
          <table className="insights-table">
            <caption>{t("phaseTwo.journey.title")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("phaseTwo.journey.step")}</th>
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
                  <th scope="row">{t(`phaseTwo.journey.steps.${row.code}`)}</th>
                  {row.cells.map((cell, col) => {
                    const rate = cell ? formatContinuation(cell.continuation, locale) : null;
                    return (
                      <td key={grid.days[col]}>
                        {cell === null ? (
                          <NotPublished t={t} />
                        ) : (
                          <>
                            <span className="insights-count">{formatNumber(cell.n_sessions, locale)}</span>
                            {rate !== null && (
                              <span className="insights-rate" data-testid="journey-continuation">
                                {" "}
                                ({rate})
                              </span>
                            )}
                          </>
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="insights-foot">{t("phaseTwo.journey.note")}</p>
    </section>
  );
}
