import type { AppLocale } from "@/i18n/routing";
import { daysWithCells, valuesOf, type SectorTrends } from "@/lib/dalila-insights";
import { InsightsGrid, type Translate } from "./insights-grid";

type Props = { data: SectorTrends; days: readonly string[]; locale: AppLocale; t: Translate };

/** The codes the platform reserves; their words come from the messages, not from the vocabulary. */
const RESERVED_CODES = ["other", "not_asked"] as const;

/**
 * The trend per sector and per day. Only the cells the API released are drawn: a day the API withholds has no
 * cell, so it shows "not shown" and never a partial breakdown or a zero.
 */
export function InsightsSectorTrends({ data, days, locale, t }: Props) {
  const columns = days.length > 0 ? days : daysWithCells(data.cells);
  const rowLabel = (code: string): string => {
    if ((RESERVED_CODES as readonly string[]).includes(code)) return t(`sectorTrends.codes.${code}`);
    const found = data.labels.find((label) => label.code === code);
    const text = found === undefined ? "" : locale === "ar" ? found.label_ar : found.label_fr;
    return text !== "" ? text : code;
  };
  return (
    <section
      className="panel insights-view"
      data-testid="insights-sector-trends"
      aria-labelledby="insights-sector-trends-title"
    >
      <h2 id="insights-sector-trends-title">{t("sectorTrends.title")}</h2>
      <p className="register-lede">{t("sectorTrends.lede")}</p>
      {!data.sector_captured && (
        <p className="insights-notice" data-testid="sector-not-captured" role="note">
          {t("sectorTrends.notCaptured")}
        </p>
      )}
      {data.cells.length === 0 && <p className="register-empty">{t("sectorTrends.empty")}</p>}
      <InsightsGrid
        testId="sector-trends-grid"
        caption={t("sectorTrends.title")}
        days={columns}
        values={valuesOf(data.cells)}
        cells={data.cells}
        rowLabel={rowLabel}
        locale={locale}
        t={t}
      />
    </section>
  );
}
