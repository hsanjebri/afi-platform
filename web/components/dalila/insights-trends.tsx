import type { AppLocale } from "@/i18n/routing";
import { daysWithCells, valuesOf, type GovernorateTrends } from "@/lib/dalila-insights";
import { InsightsGrid, type Translate } from "./insights-grid";

type Props = { data: GovernorateTrends; days: readonly string[]; locale: AppLocale; t: Translate };

/**
 * The trend per governorate and per day. The sector trend has its own view.
 */
export function InsightsTrends({ data, days, locale, t }: Props) {
  const columns = days.length > 0 ? days : daysWithCells(data.cells);
  return (
    <section className="panel insights-view" data-testid="insights-trends" aria-labelledby="insights-trends-title">
      <h2 id="insights-trends-title">{t("trends.title")}</h2>
      <p className="register-lede">{t("trends.lede")}</p>
      {data.cells.length === 0 && <p className="register-empty">{t("trends.empty")}</p>}
      <InsightsGrid
        testId="trends-grid"
        caption={t("trends.title")}
        days={columns}
        values={valuesOf(data.cells)}
        cells={data.cells}
        rowLabel={(id) => t("governorateLabel", { id })}
        locale={locale}
        t={t}
      />
    </section>
  );
}
