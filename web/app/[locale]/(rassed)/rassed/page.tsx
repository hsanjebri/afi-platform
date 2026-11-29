import { getLocale, getTranslations } from "next-intl/server";
import { Suspense } from "react";
import { DurationsChart } from "@/components/rassed/durations-chart";
import { FilterBar } from "@/components/rassed/filter-bar";
import { ForecastSection } from "@/components/rassed/forecast-section";
import { Ledger } from "@/components/rassed/ledger";
import { OfferTimeline } from "@/components/rassed/offer-timeline";
import { PhaseTwoSection } from "@/components/rassed/phase-two-section";
import { PlanGapChart } from "@/components/rassed/plan-gap-chart";
import { SignedChart } from "@/components/rassed/signed-chart";
import { Watchlist } from "@/components/rassed/watchlist";
import { Link } from "@/i18n/navigation";
import type { AppLocale } from "@/i18n/routing";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { parseDashboardQuery, type RassedDashboard as RassedDashboardData } from "@/lib/rassed-dashboard";

import { AskDataForm } from "./ask-data-form";
import { showsAskData } from "@/lib/rassed-ask";
import { currentUser } from "@/lib/session";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/**
 * Rassed home: the key figures, the offer-expiry timeline, the signed contracts, the step durations,
 * the plan gaps and the watchlist, all computed by the platform for the chosen filters.
 */
export default async function RassedDashboard({ searchParams }: PageProps<"/[locale]/rassed">) {
  const locale = (await getLocale()) as AppLocale;
  const t = (await getTranslations()) as unknown as Translate;
  const tCharts = (await getTranslations("charts")) as unknown as Translate;
  const tDashboard = (await getTranslations("dashboard")) as unknown as Translate;
  const raw = await searchParams;
  const { query, step, invalid } = parseDashboardQuery(raw);

  const user = await currentUser();
  const askData = showsAskData(user?.roles ?? []);
  let data: RassedDashboardData;
  try {
    data = await apiGet<RassedDashboardData>(`/dashboard/rassed?${query.toString()}`);
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    return (
      <section className="panel panel-empty" role="status">
        <h2>{tDashboard("unavailableTitle")}</h2>
        <p>{tDashboard("unavailableBody")}</p>
      </section>
    );
  }

  return (
    <div className="dashboard" data-testid="rassed-dashboard">
      <FilterBar filters={data.filters} options={data.options} step={step} invalid={invalid} locale={locale} t={tCharts} />
      <Ledger summary={data.summary} locale={locale} t={tCharts} tDashboard={tDashboard} ariaLabel={t("areaHints.rassed")} />
      {askData && <AskDataForm locale={locale} />}
      <div className="dash-grid">
        <div className="tile tile-wide">
          <OfferTimeline
            series={data.timeline}
            simulation={data.simulation}
            riskAccess={data.risk_access}
            locale={locale}
            t={tCharts}
          />
        </div>
        <div className="tile tile-side tile-watch">
          <Watchlist watchlist={data.watchlist} locale={locale} t={t} riskAccess={data.risk_access} />
        </div>
        <div className="tile tile-half">
          <SignedChart series={data.signed} locale={locale} t={t} />
        </div>
        <div className="tile tile-half">
          <DurationsChart durations={data.durations} locale={locale} t={tCharts} />
        </div>
        <div className="tile tile-full">
          <PlanGapChart planGaps={data.plan_gaps} step={step} locale={locale} current={raw} t={tCharts} />
        </div>
      </div>
      <Suspense fallback={<p role="status">{tCharts("phaseTwo.loading")}</p>}>
        <PhaseTwoSection query={query} raw={raw} />
      </Suspense>
      {data.risk_access && (
        <Link href="/rassed/sauver" className="exec-tool-link dash-rescue-link">
          {t("rescue.link")}
        </Link>
      )}
      <Suspense fallback={<p role="status">{tCharts("forecast.loading")}</p>}>
        <ForecastSection query={query} raw={raw} />
      </Suspense>
      <p className="dashboard-foot">{tDashboard("computed")}</p>
    </div>
  );
}
