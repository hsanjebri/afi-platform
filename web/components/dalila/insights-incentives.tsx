import type { IncentiveView } from "@/lib/dalila-insights-phase-two";
import type { Translate } from "./insights-grid";

type Props = { view: IncentiveView; t: Translate };

/**
 * Incentive awareness is not collected yet: the screen says « non collecté » and shows no figure, so nobody reads a
 * 0 as "no visitor heard of the incentives".
 */
export function InsightsIncentives({ view, t }: Props) {
  return (
    <section className="panel insights-view" data-testid="insights-incentives" aria-labelledby="insights-inc-title">
      <h2 id="insights-inc-title">{t("phaseTwo.incentives.title")}</h2>
      <p className="register-lede">{t("phaseTwo.incentives.lede")}</p>
      {view.status === "not_collected" ? (
        <p className="insights-notice" data-testid="incentives-not-collected" role="note">
          {t("phaseTwo.notCollected")}
        </p>
      ) : (
        <p className="register-empty">{t("phaseTwo.incentives.pending")}</p>
      )}
    </section>
  );
}
