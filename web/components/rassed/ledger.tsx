import type { AppLocale } from "@/i18n/routing";
import { formatNumber } from "@/lib/format";
import type { Summary } from "@/lib/rassed-dashboard";

type Translate = (key: string, values?: Record<string, string | number>) => string;

type LedgerProps = {
  summary: Summary;
  locale: AppLocale;
  /** Translator of the `charts` namespace. */
  t: Translate;
  /** Translator of the `dashboard` namespace. */
  tDashboard: Translate;
  ariaLabel?: string;
};

/** The four key figures as final server-rendered numbers, with no counting animation. */
export function Ledger({ summary, locale, t, tDashboard, ariaLabel }: LedgerProps) {
  const n = (value: number) => formatNumber(value, locale);
  const watched = summary.j120_expired > 0;
  return (
    <section className="ledger" data-testid="rassed-dashboard" aria-label={ariaLabel}>
      <div className="ledger-cell">
        <span className="counter">{n(summary.in_progress)}</span>
        <span className="ledger-label">{tDashboard("inProgress")}</span>
        <span className="ledger-hint" data-testid="ledger-total">
          {tDashboard("ofTotal", { total: summary.lots })}
        </span>
      </div>
      <div className="ledger-cell">
        <span className="counter">{n(summary.under_evaluation)}</span>
        <span className="ledger-label">{tDashboard("underEvaluation")}</span>
      </div>
      <div className="ledger-cell">
        <span className="counter">{n(summary.alerts)}</span>
        <span className="ledger-label">{tDashboard("alerts")}</span>
        {summary.urgent > 0 && (
          <span className="ledger-hint ledger-hint-alert">{tDashboard("urgent", { count: summary.urgent })}</span>
        )}
      </div>
      <div className={`ledger-cell${watched ? " ledger-cell-watched" : ""}`}>
        {watched && (
          <svg className="watch-frame" aria-hidden="true" preserveAspectRatio="none">
            <rect x="1" y="1" className="plan-watched" pathLength={1} />
            <rect x="1" y="1" className="plan-runner" pathLength={1} />
          </svg>
        )}
        <span className="counter">{n(summary.j120_expired)}</span>
        <span className="ledger-label">{tDashboard("j120Expired")}</span>
        <span className="ledger-hint">{tDashboard("j120Hint")}</span>
      </div>
      {summary.missing_dates > 0 && (
        <p className="ledger-hint ledger-missing" data-testid="ledger-missing-dates">
          {t("ledger.missingDates", { count: summary.missing_dates })}
        </p>
      )}
    </section>
  );
}
