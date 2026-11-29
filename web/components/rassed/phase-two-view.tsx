import type { AppLocale } from "@/i18n/routing";
import { dashboardHref, type RawParams } from "@/lib/rassed-dashboard";
import type { LoadPlan, PhaseTwoCharts } from "@/lib/rassed-phase-two";

import { BudgetChart } from "./budget-chart";
import { CommitteeLoadChart } from "./committee-load-chart";
import { PenaltyChart } from "./penalty-chart";
import { ZoneMap } from "./zone-map";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/** The phase 2 charts, laid out. Sync and given its data, so it can be rendered in tests. */
export function PhaseTwoView({
  data,
  plan,
  current,
  locale,
  t,
}: {
  data: PhaseTwoCharts | null;
  plan: LoadPlan;
  current: RawParams;
  locale: AppLocale;
  t: Translate;
}) {
  if (data === null)
    return (
      <section className="panel panel-empty" role="status" data-testid="phase-two-unavailable">
        <h2>{t("charts.phaseTwo.unavailableTitle")}</h2>
        <p>{t("charts.phaseTwo.unavailableBody")}</p>
      </section>
    );
  const hrefs = {
    optimised: dashboardHref(locale, current, { load_plan: null }),
    current_practice: dashboardHref(locale, current, { load_plan: "current_practice" }),
  };
  return (
    <section className="phase-two" data-testid="phase-two" aria-labelledby="phase-two-title">
      <h2 id="phase-two-title">{t("charts.phaseTwo.title")}</h2>
      <p>{t("charts.phaseTwo.lede")}</p>
      <div className="dash-grid">
        <div className="tile tile-half">
          <CommitteeLoadChart
            load={data.committee_load}
            status={data.committee_load_status}
            plan={plan}
            hrefs={hrefs}
            locale={locale}
            t={t}
          />
        </div>
        <div className="tile tile-half">
          <PenaltyChart chart={data.penalties} locale={locale} t={t} />
        </div>
        <div className="tile tile-half">
          <BudgetChart series={data.budget} locale={locale} t={t} />
        </div>
        <div className="tile tile-half">
          <ZoneMap map={data.zones} locale={locale} t={t} />
        </div>
      </div>
    </section>
  );
}
