import { getLocale, getTranslations } from "next-intl/server";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { canDecide, statusKey, type InternalRuleState } from "@/lib/internal-rules";
import { currentUser } from "@/lib/session";
import { DecideForm } from "./decide-form";

/**
 * The internal rules (#62): each is active only after a named person validated the snapshot they reviewed. The
 * state and the fingerprint come from the API; this screen records the person's decision and computes nothing.
 */
export default async function InternalRules() {
  const locale = await getLocale();
  const t = await getTranslations("internalRules");
  const tDash = await getTranslations("dashboard");
  let rules: InternalRuleState[];
  try {
    rules = await apiGet<InternalRuleState[]>("/rules/internal");
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    return (
      <section className="panel panel-empty" role="status">
        <h2>{tDash("unavailableTitle")}</h2>
        <p>{tDash("unavailableBody")}</p>
      </section>
    );
  }
  const user = await currentUser();
  const allowed = user !== null && canDecide(user.roles);
  return (
    <div className="internal-rules">
      <header>
        <h2>{t("title")}</h2>
        <p>{t("lede")}</p>
      </header>
      {rules.map((rule) => {
        const key = statusKey(rule);
        return (
          <section key={rule.rule_id} className="panel" aria-labelledby={`rule-${rule.rule_id}`}>
            <h3 id={`rule-${rule.rule_id}`}>{t(`rules.${rule.rule_id}`)}</h3>
            <p className="internal-status" data-status={key}>
              {t(`status.${key}`)}
            </p>
            <p>{t("label")}</p>
            {rule.note && <p>{t("note", { id: rule.note })}</p>}
            {allowed ? (
              <div className="internal-actions">
                {key !== "active" && <DecideForm rule={rule.rule_id} action="validate" fingerprint={rule.fingerprint} locale={locale} />}
                {key !== "inactive" && <DecideForm rule={rule.rule_id} action="deactivate" locale={locale} />}
                <DecideForm rule={rule.rule_id} action="undo" locale={locale} />
              </div>
            ) : (
              <p>{t("readOnly")}</p>
            )}
          </section>
        );
      })}
    </div>
  );
}
