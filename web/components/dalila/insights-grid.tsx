import type { AppLocale } from "@/i18n/routing";
import { formatDate, formatNumber } from "@/lib/format";
import { fillGrid, isNotShown, type DalilaCell } from "@/lib/dalila-insights";

export type Translate = (key: string, values?: Record<string, string | number>) => string;

/** The text of an unreleased cell. It is never 0: a held cell and an empty one look the same. */
export function NotShown({ t }: { t: Translate }) {
  return (
    <span className="not-shown" data-testid="not-shown">
      {t("notShown")}
    </span>
  );
}

type GridProps = {
  caption: string;
  /** The day columns, in order. */
  days: readonly string[];
  /** The values (rows), in display order. */
  values: readonly string[];
  cells: readonly DalilaCell[];
  rowLabel: (value: string) => string;
  locale: AppLocale;
  t: Translate;
  testId: string;
};

/** One row per value, one column per day: a released cell shows its searches, any other shows "not shown". */
export function InsightsGrid({ caption, days, values, cells, rowLabel, locale, t, testId }: GridProps) {
  const grid = fillGrid(cells, days, values);
  return (
    <div className="insights-scroll" data-testid={testId}>
      <table className="insights-table">
        <caption>{caption}</caption>
        <thead>
          <tr>
            <th scope="col">{t("dayColumn")}</th>
            {days.map((day) => (
              <th key={day} scope="col">
                <time dateTime={day}>{formatDate(day, locale)}</time>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {values.map((value, row) => (
            <tr key={value} data-row={value}>
              <th scope="row">{rowLabel(value)}</th>
              {grid[row]!.map((cell, col) => (
                <td key={days[col]}>
                  {isNotShown(cell) ? <NotShown t={t} /> : <span className="insights-count">{formatNumber(cell.n_events, locale)}</span>}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
