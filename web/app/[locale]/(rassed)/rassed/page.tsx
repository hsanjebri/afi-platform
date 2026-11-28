import type { CSSProperties } from "react";
import { getLocale, getTranslations } from "next-intl/server";
import { Counter } from "@/components/counter";
import { Link } from "@/i18n/navigation";
import { RiskLine } from "@/components/risk-line";
import { ApiUnavailable, apiGet } from "@/lib/api";
import {
  deadlineGauge,
  lotNumber,
  pipeline,
  statusCounts,
  summarize,
  watchlist,
  type Alert,
  type TenderLot,
} from "@/lib/dashboard";
import { risksByLot, type LotRisk, type OpenRisks } from "@/lib/risk";

/** The risks by lot, or null when GET /or/risks fails: the rest of the dashboard still shows. */
async function loadRisks(): Promise<Map<string, LotRisk> | null> {
  try {
    return risksByLot((await apiGet<OpenRisks>("/or/risks")).lots);
  } catch {
    return null;
  }
}

/** Rassed home: key figures, the deadlines to handle first, and where the lots stand. */
export default async function RassedDashboard() {
  const locale = await getLocale();
  const t = await getTranslations();
  const risks = loadRisks(); // started now, awaited after the facts: a slow or failed risk never blocks them
  let lots: TenderLot[];
  let alerts: Alert[];
  try {
    [lots, alerts] = await Promise.all([apiGet<TenderLot[]>("/tenders"), apiGet<Alert[]>("/alerts")]);
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    return (
      <section className="panel panel-empty" role="status">
        <h2>{t("dashboard.unavailableTitle")}</h2>
        <p>{t("dashboard.unavailableBody")}</p>
      </section>
    );
  }

  const riskByLot = await risks;
  const s = summarize(lots, alerts);
  const counts = statusCounts(lots);
  const date = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { dateStyle: "medium" });

  return (
    <div className="dashboard">
      <section className="ledger" aria-label={t("areaHints.rassed")}>
        <div className="ledger-cell">
          <Counter value={s.inProgress} locale={locale} />
          <span className="ledger-label">{t("dashboard.inProgress")}</span>
          <span className="ledger-hint">{t("dashboard.ofTotal", { total: s.lots })}</span>
        </div>
        <div className="ledger-cell">
          <Counter value={s.underEvaluation} locale={locale} />
          <span className="ledger-label">{t("dashboard.underEvaluation")}</span>
        </div>
        <div className="ledger-cell">
          <Counter value={s.alerts} locale={locale} />
          <span className="ledger-label">{t("dashboard.alerts")}</span>
          {s.urgent > 0 && <span className="ledger-hint ledger-hint-alert">{t("dashboard.urgent", { count: s.urgent })}</span>}
        </div>
        <div className={`ledger-cell${s.j120Expired > 0 ? " ledger-cell-watched" : ""}`}>
          {s.j120Expired > 0 && (
            <svg className="watch-frame" aria-hidden="true" preserveAspectRatio="none">
              <rect x="1" y="1" className="plan-watched" pathLength={1} />
              <rect x="1" y="1" className="plan-runner" pathLength={1} />
            </svg>
          )}
          <Counter value={s.j120Expired} locale={locale} />
          <span className="ledger-label">{t("dashboard.j120Expired")}</span>
          <span className="ledger-hint">{t("dashboard.j120Hint")}</span>
        </div>
      </section>

      <div className="dashboard-columns">
        <section className="panel">
          <h2>{t("dashboard.watchTitle")}</h2>
          {alerts.length === 0 ? (
            <p className="muted">{t("dashboard.watchEmpty")}</p>
          ) : (
            <ol className="watchlist">
              {watchlist(alerts).map((a, i) => (
                <li key={`${a.lot_id}-${a.milestone}`} className={`watch-row level-${a.level}`} style={{ "--i": i } as CSSProperties}>
                  <span className="watch-lot">
                    {lotNumber(a.lot_id) === null
                      ? t("dashboard.tender", { n: a.n })
                      : t("dashboard.tenderLot", { n: a.n, lot: lotNumber(a.lot_id)! })}
                  </span>
                  <span className="watch-what">
                    {t.has(`milestone.${a.milestone}`) ? t(`milestone.${a.milestone}`) : a.milestone}
                    <span className="rule-kind">{t(`ruleKind.${a.kind}`)}</span>
                  </span>
                  <span className="watch-gauge" aria-hidden="true">
                    <span style={{ "--fill": deadlineGauge(a.days_left) } as CSSProperties} />
                  </span>
                  <span className="watch-when">
                    <strong>
                      {a.days_left < 0
                        ? t("dashboard.overdueBy", { days: -a.days_left })
                        : a.days_left === 0
                          ? t("dashboard.dueToday")
                          : t("dashboard.dueIn", { days: a.days_left })}
                    </strong>
                    <span>{t("dashboard.dueOn", { date: date.format(new Date(a.due)) })}</span>
                  </span>
                  <span className="watch-level">{t(`level.${a.level}`)}</span>
                  <RiskLine risk={riskByLot === null ? null : riskByLot.get(a.lot_id)} />
                </li>
              ))}
            </ol>
          )}
          <Link href="/rassed/alerts" className="panel-more">
            {t("dashboard.allAlerts")}
          </Link>
        </section>

        <section className="panel">
          <h2>{t("dashboard.pipelineTitle")}</h2>
          <ol className="pipeline">
            {pipeline(lots).map((step, i) => (
              <li key={step.status} style={{ "--share": step.share, "--i": i } as CSSProperties}>
                <span className="pipeline-label">{t(`status.${step.status}`)}</span>
                <span className="pipeline-bar" aria-hidden="true" />
                <span className="pipeline-count">{step.count}</span>
              </li>
            ))}
          </ol>
          <p className="muted pipeline-note">
            {t("dashboard.outside", { notLaunched: counts.not_launched, unsuccessful: counts.unsuccessful })}
          </p>
        </section>
      </div>
      <p className="dashboard-foot">{t("dashboard.computed")}</p>
    </div>
  );
}
