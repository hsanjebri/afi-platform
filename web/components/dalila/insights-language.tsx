import type { AppLocale } from "@/i18n/routing";
import { formatDate, formatNumber } from "@/lib/format";
import { languageGrid, type LanguageCell } from "@/lib/dalila-insights-phase-two";
import type { Translate } from "./insights-grid";
import { NotPublished } from "./insights-phase-two-parts";

type Props = { cells: readonly LanguageCell[]; locale: AppLocale; t: Translate };

/** Language of the conversation: sessions per day; a language with no released cell reads "non publié", never 0. */
export function InsightsLanguage({ cells, locale, t }: Props) {
  const grid = languageGrid(cells);
  return (
    <section className="panel insights-view" data-testid="insights-language" aria-labelledby="insights-language-title">
      <h2 id="insights-language-title">{t("phaseTwo.language.title")}</h2>
      <p className="register-lede">{t("phaseTwo.language.lede")}</p>
      {grid.rows.length === 0 ? (
        <p className="register-empty" data-testid="language-empty">
          {t("phaseTwo.language.empty")}
        </p>
      ) : (
        <div className="insights-scroll">
          <table className="insights-table">
            <caption>{t("phaseTwo.language.title")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("phaseTwo.language.language")}</th>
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
                  <th scope="row">{t(`phaseTwo.language.codes.${row.code}`)}</th>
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
      <p className="insights-foot">{t("phaseTwo.language.note")}</p>
    </section>
  );
}
