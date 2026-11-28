import { getTranslations } from "next-intl/server";
import { Link } from "@/i18n/navigation";
import { atRisk, blockingStep, riskPercent, riskTone, type LotRisk } from "@/lib/risk";

/**
 * One lot's offer-expiry risk under its dashboard row: the percentage as a coloured chip, the step the
 * lot is waiting for, and whether the figure is simulated or observed. `null` = the risk service failed;
 * `undefined` = no risk for this lot (closed lots have none).
 */
export async function RiskLine({ risk }: { risk: LotRisk | null | undefined }) {
  const t = await getTranslations("risk");
  const tSave = await getTranslations("save");
  if (risk === undefined) return null;
  if (risk === null) {
    return (
      <span className="watch-risk">
        <span className="risk-chip risk-none">{t("unavailable")}</span>
      </span>
    );
  }
  const pct = riskPercent(risk.risk, risk.simulated);
  const step = blockingStep(risk);
  return (
    <span className="watch-risk">
      <span className={`risk-chip risk-${riskTone(risk.risk)}`} aria-label={t("aria", { pct })}>
        <bdi dir="ltr">{pct}</bdi>
      </span>
      {step ? (
        <span className="risk-step">{t("waitingFor", { step: t(`step.${step}`) })}</span>
      ) : risk.flags?.includes("expired") ? (
        <span className="risk-step">{t("expired")}</span>
      ) : null}
      <span className="risk-basis">{risk.simulated ? t("simulated") : t("observed")}</span>
      {atRisk(risk) && (
        <Link href={`/rassed/sauver/${risk.n}`} className="risk-save">
          {tSave("link")}
        </Link>
      )}
    </span>
  );
}
