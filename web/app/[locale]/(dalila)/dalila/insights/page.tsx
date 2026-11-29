import { getLocale, getTranslations } from "next-intl/server";
import { InsightsChannel } from "@/components/dalila/insights-channel";
import { InsightsDemandSupply } from "@/components/dalila/insights-demand-supply";
import { InsightsIncentives } from "@/components/dalila/insights-incentives";
import { InsightsJourney } from "@/components/dalila/insights-journey";
import { InsightsLanguage } from "@/components/dalila/insights-language";
import { InsightsSectorTrends } from "@/components/dalila/insights-sector-trends";
import { InsightsTrends } from "@/components/dalila/insights-trends";
import { InsightsUnanswered } from "@/components/dalila/insights-unanswered";
import { InsightsUnmet } from "@/components/dalila/insights-unmet";
import "@/components/dalila/insights.css";
import type { AppLocale } from "@/i18n/routing";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { phaseTwoQuery, type DalilaPhaseTwo } from "@/lib/dalila-insights-phase-two";
import { parseWindowQuery, windowDays, zoneLabel, type DalilaDashboard } from "@/lib/dalila-insights";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/**
 * Dalila insights: four views of what visitors ask, built by the platform from the released nightly summaries.
 * A console page: the session and the role are checked by the console layout and again by the API.
 */
export default async function DalilaInsights({ searchParams }: PageProps<"/[locale]/dalila/insights">) {
  const locale = (await getLocale()) as AppLocale;
  const t = (await getTranslations("dalilaInsights")) as unknown as Translate;
  const raw = await searchParams;
  const query = parseWindowQuery(raw);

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

  // phase 2 (#40) has its own route: when it is down the four first views stay on screen
  let phaseTwo: DalilaPhaseTwo | null = null;
  try {
    phaseTwo = await apiGet<DalilaPhaseTwo>(`/dashboard/dalila/phase-two?${phaseTwoQuery(raw).toString()}`);
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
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
      <InsightsSectorTrends data={data.sector_trends} days={days} locale={locale} t={t} />
      <InsightsTrends data={data.governorate_trends} days={days} locale={locale} t={t} />
      <InsightsUnanswered data={data.unanswered} locale={locale} t={t} />
      <section className="register-head insights-head" data-testid="insights-phase-two">
        <h2>{t("phaseTwo.title")}</h2>
        <p className="register-lede">{t("phaseTwo.lede")}</p>
      </section>
      {phaseTwo === null ? (
        <section className="panel panel-empty" role="status" data-testid="phase-two-unavailable">
          <h2>{t("phaseTwo.unavailableTitle")}</h2>
          <p>{t("phaseTwo.unavailableBody")}</p>
        </section>
      ) : (
        <>
          <InsightsJourney cells={phaseTwo.journey} locale={locale} t={t} />
          <InsightsLanguage cells={phaseTwo.language} locale={locale} t={t} />
          <InsightsChannel view={phaseTwo.channel} locale={locale} t={t} />
          <InsightsIncentives view={phaseTwo.incentives} t={t} />
        </>
      )}
    </div>
  );
}
