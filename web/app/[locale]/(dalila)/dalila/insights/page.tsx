import { getLocale, getTranslations } from "next-intl/server";
import { InsightsDemandSupply } from "@/components/dalila/insights-demand-supply";
import { InsightsTrends } from "@/components/dalila/insights-trends";
import { InsightsUnanswered } from "@/components/dalila/insights-unanswered";
import { InsightsUnmet } from "@/components/dalila/insights-unmet";
import "@/components/dalila/insights.css";
import type { AppLocale } from "@/i18n/routing";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { parseWindowQuery, windowDays, zoneLabel, type DalilaDashboard } from "@/lib/dalila-insights";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/**
 * Dalila insights: four views of what visitors ask, built by the platform from the released nightly summaries.
 * A console page: the session and the role are checked by the console layout and again by the API.
 */
export default async function DalilaInsights({ searchParams }: PageProps<"/[locale]/dalila/insights">) {
  const locale = (await getLocale()) as AppLocale;
  const t = (await getTranslations("dalilaInsights")) as unknown as Translate;
  const query = parseWindowQuery(await searchParams);

  let data: DalilaDashboard;
  try {
    data = await apiGet<DalilaDashboard>(`/dashboard/dalila?${query.toString()}`);
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    return (
      <section className="panel panel-empty" role="status">
        <h2>{t("unavailableTitle")}</h2>
        <p>{t("unavailableBody")}</p>
      </section>
    );
  }

  const days = windowDays(data.day_from, data.day_to);
  const zones = new Map(data.demand_supply.rows.map((row) => [String(row.zone_code), row]));
  const zoneName = (code: string) => {
    const row = zones.get(code);
    return row ? zoneLabel(row, locale, (c) => t("zoneFallback", { code: c })) : t("zoneFallback", { code });
  };

  return (
    <div className="register insights" data-testid="dalila-insights" dir={locale === "ar" ? "rtl" : "ltr"} lang={locale}>
      <section className="register-head insights-head">
        <h2>{t("title")}</h2>
        <p className="register-lede">{t("lede")}</p>
        <p className="insights-foot" data-testid="insights-window">
          {t("window", { from: formatDate(data.day_from, locale), to: formatDate(data.day_to, locale) })}
        </p>
        <p className="insights-notice" data-testid="min-sessions-notice" role="note">
          {t("minSessions", { min: data.min_sessions })}
        </p>
        <p className="insights-foot">{t("notShownHint")}</p>
      </section>
      <InsightsDemandSupply data={data.demand_supply} locale={locale} t={t} />
      <InsightsUnmet data={data.unmet_demand} days={days} zoneName={zoneName} locale={locale} t={t} />
      <InsightsTrends data={data.sector_trends} days={days} locale={locale} t={t} />
      <InsightsUnanswered data={data.unanswered} locale={locale} t={t} />
    </div>
  );
}
