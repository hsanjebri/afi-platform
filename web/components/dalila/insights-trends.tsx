import type { AppLocale } from "@/i18n/routing";
import { daysWithCells, valuesOf, type SectorTrends } from "@/lib/dalila-insights";
import { InsightsGrid, type Translate } from "./insights-grid";

type Props = { data: SectorTrends; days: readonly string[]; locale: AppLocale; t: Translate };

/**
 * View 3: the trend per governorate. The sector is not asked of visitors, so the screen says so instead of
 * showing a sector the code never had.
 */
export function InsightsTrends({ data, days, locale, t }: Props) {
  const columns = days.length > 0 ? days : daysWithCells(data.cells);
  return (
    <section className="panel insights-view" data-testid="insights-trends" aria-labelledby="insights-trends-title">
      <h2 id="insights-trends-title">{t("trends.title")}</h2>
      <p className="register-lede">{t("trends.lede")}</p>
      {!data.sector_captured && (
        <p className="insights-notice" data-testid="sector-not-captured" role="note">
          {t("trends.sectorNotCaptured")}
        </p>
      )}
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
