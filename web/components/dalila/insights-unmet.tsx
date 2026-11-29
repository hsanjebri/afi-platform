import type { AppLocale } from "@/i18n/routing";
import { bandLabelKey, daysWithCells, valuesOf, type DalilaCell, type UnmetDemand } from "@/lib/dalila-insights";
import { InsightsGrid, type Translate } from "./insights-grid";

type Props = {
  data: UnmetDemand;
  /** The window's days: a day with no released cell stays a column and reads "not shown". */
  days: readonly string[];
  zoneName: (code: string) => string;
  locale: AppLocale;
  t: Translate;
};

/** View 2: searches that found nothing or fewer than three lots, by day, zone, governorate, band and outcome. */
export function InsightsUnmet({ data, days, zoneName, locale, t }: Props) {
  const all = [...data.daily_total, ...data.by_zone, ...data.by_governorate, ...data.by_area_band, ...data.by_outcome];
  const columns = days.length > 0 ? days : daysWithCells(all);
  const parts: { key: string; title: string; cells: DalilaCell[]; label: (value: string) => string }[] = [
    { key: "daily", title: t("unmet.daily"), cells: data.daily_total, label: () => t("unmet.daily") },
    { key: "zone", title: t("unmet.byZone"), cells: data.by_zone, label: zoneName },
    { key: "governorate", title: t("unmet.byGovernorate"), cells: data.by_governorate, label: (id) => t("governorateLabel", { id }) },
    { key: "band", title: t("unmet.byBand"), cells: data.by_area_band, label: (band) => t(bandLabelKey(band)) },
    { key: "outcome", title: t("unmet.byOutcome"), cells: data.by_outcome, label: (outcome) => t(`outcomes.${outcome}`) },
  ];
  const empty = all.length === 0;
  return (
    <section className="panel insights-view" data-testid="insights-unmet" aria-labelledby="insights-unmet-title">
      <h2 id="insights-unmet-title">{t("unmet.title")}</h2>
      <p className="register-lede">{t("unmet.lede")}</p>
      {empty && <p className="register-empty">{t("unmet.empty")}</p>}
      {parts.map((part) => (
        <InsightsGrid
          key={part.key}
          testId={`unmet-${part.key}`}
          caption={part.title}
          days={columns}
          values={part.key === "daily" ? ["total"] : valuesOf(part.cells)}
          cells={part.key === "daily" ? part.cells.map((cell) => ({ ...cell, value: "total" })) : part.cells}
          rowLabel={part.label}
          locale={locale}
          t={t}
        />
      ))}
      <p className="insights-foot">{t("bandsNote")}</p>
    </section>
  );
}
