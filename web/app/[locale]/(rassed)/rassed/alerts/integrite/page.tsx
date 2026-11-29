import type { CSSProperties } from "react";
import { getLocale, getTranslations } from "next-intl/server";
import { Link } from "@/i18n/navigation";
import type { AppLocale } from "@/i18n/routing";
import { canAcknowledge, parseId, tone, type StoredAlert } from "@/lib/alerts";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { lotNumber } from "@/lib/dashboard";
import {
  flagLabel,
  formatAmount,
  isIntegrity,
  reasonLabel,
  ruleName,
  signalName,
  thresholdLabel,
  type IntegrityView,
} from "@/lib/integrity";
import { currentUser } from "@/lib/session";
import { AcknowledgeForm } from "../acknowledge-form";

/**
 * The integrity signals: possible split purchases, single offers and abnormally low offers, with
 * each rule's threshold, the value compared and what was left unevaluated. Every figure is computed
 * by the platform; a signal is for a person to review, never an accusation, and nothing is sent.
 */
export default async function IntegrityPage({ searchParams }: PageProps<"/[locale]/rassed/alerts/integrite">) {
  const locale = (await getLocale()) as AppLocale;
  const t = await getTranslations();
  const query = await searchParams;
  const doneId = parseId(query.done);

  let view: IntegrityView;
  const user = await currentUser();
  try {
    view = await apiGet<IntegrityView>("/alerts/integrity");
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    if (error.status === 403 || error.status === 404) {
      return (
        <section className="panel panel-empty" role="status">
          <h2>{t("integrity.title")}</h2>
          <p>{t("integrity.restricted")}</p>
        </section>
      );
    }
    return (
      <section className="panel panel-empty" role="status">
        <h2>{t("dashboard.unavailableTitle")}</h2>
        <p>{t("dashboard.unavailableBody")}</p>
      </section>
    );
  }

  const rows = view.alerts.filter(isIntegrity);
  const mayAcknowledge = user !== null && canAcknowledge(user.roles);
  const amount = (value: string) => formatAmount(value, locale);
  const lotName = (a: StoredAlert) => {
    // Tender lot ids start with a digit; plan-line ids ("tender-3", "consultation-2") start with a letter.
    if (!/^\d/.test(a.lot_id)) return t("integrity.planLine", { n: a.n });
    const lot = lotNumber(a.lot_id);
    return lot === null ? t("dashboard.tender", { n: a.n }) : t("dashboard.tenderLot", { n: a.n, lot });
  };

  return (
    <div className="register">
      <section className="register-head" aria-label={t("integrity.title")}>
        <h2 className="register-title">{t("integrity.title")}</h2>
        <p className="register-lede">{t("integrity.lede")}</p>
        <p className="register-lede">
          <strong>{t("integrity.notAccusation")}</strong>
        </p>
        <nav className="register-views" aria-label={t("integrity.back")}>
          <Link href="/rassed/alerts">{t("integrity.back")}</Link>
        </nav>
      </section>

      {rows.length === 0 ? (
        <section className="panel register-empty" role="status">
          <p>{t("integrity.empty")}</p>
        </section>
      ) : (
        <ol className="register-list">
          {rows.map((a, i) => {
            const e = a.evidence ?? null;
            const flags = [...new Set([...a.flags, ...(a.rule_status === "to_confirm" ? ["to_confirm"] : [])])];
            const label = `${t(`integrity.${signalName(a.milestone)}`)}, ${lotName(a)}`;
            return (
              <li
                key={a.id}
                className={`entry tone-${tone(a.level)} status-${a.status}`}
                style={{ "--i": Math.min(i, 12) } as CSSProperties}
              >
                <div className="entry-main">
                  <div className="entry-what">
                    <span className="entry-milestone">{t(`integrity.${signalName(a.milestone)}`)}</span>
                    <span className="entry-rule">
                      {t(`integrity.${ruleName(a.rule_id)}`)}
                      {" · "}
                      {t("alerts.rule", { kind: t(`ruleKind.${a.kind}`) })}
                      {flags.map((f) => (
                        <span key={f} className="entry-flag">
                          {t(`integrity.${flagLabel(f)}`)}
                        </span>
                      ))}
                      {e?.article && e.version && (
                        <span className="entry-ref">{t("integrity.legalRef", { article: e.article, version: e.version })}</span>
                      )}
                    </span>
                  </div>

                  <div className="entry-action">
                    {a.status === "acknowledged" ? (
                      <span className={`stamp${a.id === doneId ? " stamp-fresh" : ""}`} role={a.id === doneId ? "status" : undefined}>
                        {t("alerts.acknowledged")}
                      </span>
                    ) : a.status === "resolved" ? (
                      <span className="entry-closed">{t("alerts.closed")}</span>
                    ) : mayAcknowledge ? (
                      <AcknowledgeForm id={a.id} locale={locale} view="open" level={null} register="integrity" label={label} />
                    ) : (
                      <span className="entry-pending">{t("alerts.pending")}</span>
                    )}
                  </div>
                </div>

                {e && (
                  <dl className="entry-evidence">
                    <div>
                      <dt>{t(`integrity.${thresholdLabel(e.threshold_name)}`)}</dt>
                      <dd>
                        <span>{t("integrity.thresholdValue")} : </span>
                        {amount(e.threshold_value)}
                      </dd>
                    </div>
                    <div>
                      <dt>{t("integrity.comparedValue")}</dt>
                      <dd>{amount(e.compared_value)}</dd>
                    </div>
                    {e.estimate !== null && (
                      <div>
                        <dt>{t("integrity.estimate")}</dt>
                        <dd>{amount(e.estimate)}</dd>
                      </div>
                    )}
                    {e.category !== null && (
                      <div>
                        <dt>{t("integrity.category")}</dt>
                        <dd>{e.category}</dd>
                      </div>
                    )}
                    <div>
                      <dt>{t("integrity.formula")}</dt>
                      <dd>{e.formula}</dd>
                    </div>
                    {e.members.length > 0 && (
                      <div>
                        <dt>{t("integrity.members")}</dt>
                        <dd>
                          <ul>
                            {e.members.map((m) => (
                              <li key={`${m.ref_kind}:${m.ref}`}>
                                {m.ref_kind === "lot" ? t("integrity.lot", { n: m.n, ref: m.ref }) : t("integrity.planLine", { n: m.n })}
                                {m.amount !== null && ` · ${t("integrity.amount")} : ${amount(m.amount)}`}
                              </li>
                            ))}
                          </ul>
                        </dd>
                      </div>
                    )}
                  </dl>
                )}
                <p className="entry-note">{t("integrity.notAccusation")}</p>
              </li>
            );
          })}
        </ol>
      )}

      <section className="panel" aria-label={t("integrity.coverage.title")}>
        <h3>{t("integrity.coverage.title")}</h3>
        <ul>
          {view.coverage.map((c) => {
            const reasons = Object.entries(c.not_evaluated);
            return (
              <li key={c.rule_id}>
                <strong>{t(`integrity.${ruleName(c.rule_id)}`)}</strong>
                {" · "}
                {t(`ruleKind.${c.kind}`)}
                {c.status === "to_confirm" && <span className="entry-flag">{t("alerts.toConfirm")}</span>}
                {" · "}
                {t("integrity.coverage.evaluated")} : {c.evaluated}
                {" · "}
                {t("integrity.coverage.signals")} : {c.signals}
                <div>
                  {t("integrity.coverage.notEvaluated")} :{" "}
                  {reasons.length === 0
                    ? t("integrity.coverage.none")
                    : reasons
                        .map(([reason, count]) => t("integrity.coverage.count", { reason: t(`integrity.${reasonLabel(reason)}`), count }))
                        .join(" ; ")}
                </div>
              </li>
            );
          })}
        </ul>
      </section>

      <p className="dashboard-foot">{t("alerts.foot")}</p>
    </div>
  );
}
