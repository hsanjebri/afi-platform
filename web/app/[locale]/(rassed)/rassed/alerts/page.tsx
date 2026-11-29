import type { CSSProperties } from "react";
import { getLocale, getTranslations } from "next-intl/server";
import { Link } from "@/i18n/navigation";
import {
  actor,
  canAcknowledge,
  parseId,
  parseLevel,
  parseView,
  register,
  registerHref,
  tally,
  tone,
  VIEWS,
  type AlertHistoryEntry,
  type StoredAlert,
} from "@/lib/alerts";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { deadlineGauge, LEVELS, lotNumber } from "@/lib/dashboard";
import { currentUser } from "@/lib/session";
import { daysBetween, tunisToday } from "@/lib/tender-file";
import { PrepareDraft } from "@/components/prepare-draft";
import { canPrepareDraft } from "@/lib/rassed-tools";
import { prepareReminder } from "../prepare-actions";
import { AcknowledgeForm } from "./acknowledge-form";

/**
 * The alert register: every stored alert with its rule, due date and status. Alerts are raised and
 * resolved by the daily sync; a person can only acknowledge one, and nothing is sent when they do.
 */
export default async function AlertRegister({ searchParams }: PageProps<"/[locale]/rassed/alerts">) {
  const locale = await getLocale();
  const t = await getTranslations();
  // Counted from today, not the stored `days_left` of the last morning run: the same count as the tender file.
  const today = tunisToday();
  const daysLeft = (a: { due: string }) => daysBetween(today, a.due.slice(0, 10));
  const query = await searchParams;
  const view = parseView(query.view);
  const level = parseLevel(query.level);
  const openId = parseId(query.open);
  const doneId = parseId(query.done);

  let alerts: StoredAlert[];
  let history: AlertHistoryEntry[] | null = null;
  const user = await currentUser();
  try {
    alerts = await apiGet<StoredAlert[]>("/alerts/stored");
    if (openId !== null && alerts.some((a) => a.id === openId)) {
      history = await apiGet<AlertHistoryEntry[]>(`/alerts/${openId}/history`);
    }
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    return (
      <section className="panel panel-empty" role="status">
        <h2>{t("dashboard.unavailableTitle")}</h2>
        <p>{t("dashboard.unavailableBody")}</p>
      </section>
    );
  }

  const counts = tally(alerts);
  const rows = register(alerts, view, level);
  const mayAcknowledge = user !== null && canAcknowledge(user.roles);
  const dateFmt = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { dateStyle: "medium" });
  const timeFmt = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { dateStyle: "medium", timeStyle: "short" });
  const lotName = (a: StoredAlert) => {
    const lot = lotNumber(a.lot_id);
    return lot === null ? t("dashboard.tender", { n: a.n }) : t("dashboard.tenderLot", { n: a.n, lot });
  };
  const milestoneName = (m: string) => (t.has(`milestone.${m}`) ? t(`milestone.${m}`) : m);
  const mayPrepare = user !== null && canPrepareDraft(user.roles);

  return (
    <div className="register">
      <section className="register-head" aria-label={t("alerts.summary")}>
        <h2 className="register-title">{t("alerts.title")}</h2>
        <p className="register-lede">
          <Link href="/rassed/alerts/integrite">{t("alerts.integrityLink")}</Link>
        </p>
        <p className="register-lede">
          {counts.toAcknowledge === 0
            ? t("alerts.ledeNone", { open: counts.open })
            : t("alerts.lede", { pending: counts.toAcknowledge, open: counts.open })}
          {counts.urgent > 0 && <strong> {t("alerts.ledeUrgent", { count: counts.urgent })}</strong>}
        </p>
        <div className="register-toolbar">
        <nav className="register-views" aria-label={t("alerts.views")}>
          {VIEWS.map((v) => (
            <Link key={v} href={registerHref(v, null)} aria-current={v === view ? "page" : undefined}>
              {t(`alerts.view.${v}`)}
              <span className="register-count">{v === "open" ? counts.open : counts.resolved}</span>
            </Link>
          ))}
        </nav>
        {view === "open" && (
          <nav className="register-levels" aria-label={t("alerts.levels")}>
            <Link href={registerHref(view, null)} aria-current={level === null ? "true" : undefined}>
              {t("alerts.allLevels")}
            </Link>
            {LEVELS.map((l) => (
              <Link
                key={l}
                href={registerHref(view, l)}
                className={`tone-${tone(l)}`}
                aria-current={level === l ? "true" : undefined}
              >
                {t(`level.${l}`)} <span className="register-count">{counts.byLevel[l]}</span>
              </Link>
            ))}
          </nav>
        )}
        </div>
      </section>

      {rows.length === 0 ? (
        <section className="panel register-empty" role="status">
          <h2>{t(view === "open" ? "alerts.emptyOpenTitle" : "alerts.emptyResolvedTitle")}</h2>
          <p>{t(view === "open" ? "alerts.emptyOpenBody" : "alerts.emptyResolvedBody")}</p>
        </section>
      ) : (
        <div className="register-table">
        <div className="register-columns" aria-hidden="true">
          <span>{t("alerts.columns.tender")}</span>
          <span>{t("alerts.columns.due")}</span>
          <span>{t("alerts.columns.level")}</span>
          <span>{t("alerts.columns.action")}</span>
        </div>
        <ol className="register-list">
          {rows.map((a, i) => {
            const isOpen = a.id === openId;
            const ref = a.legal_reference;
            return (
              <li
                key={a.id}
                className={`entry tone-${tone(a.level)} status-${a.status}`}
                style={{ "--i": Math.min(i, 12) } as CSSProperties}
              >
                <div className="entry-main">
                  <span className="entry-avatar" aria-hidden="true">
                    {a.n}
                  </span>
                  <div className="entry-what">
                    <span className="entry-lot">{lotName(a)}</span>
                    <span className="entry-milestone">{milestoneName(a.milestone)}</span>
                    <span className="entry-rule">
                      {t("alerts.rule", { kind: t(`ruleKind.${a.kind}`) })}
                      {a.rule_status === "to_confirm" && <span className="entry-flag">{t("alerts.toConfirm")}</span>}
                      {ref && (
                        <span className="entry-ref">
                          {t("alerts.legalRef", { article: ref.article, version: ref.version, date: dateFmt.format(new Date(ref.due)) })}
                        </span>
                      )}
                    </span>
                  </div>

                  <div className="entry-when">
                    {a.status === "resolved" ? (
                      <>
                        <strong>{t("alerts.closedOn", { date: a.resolved_at ? dateFmt.format(new Date(a.resolved_at)) : "?" })}</strong>
                        <span>{t("dashboard.dueOn", { date: dateFmt.format(new Date(a.due)) })}</span>
                      </>
                    ) : (
                      <>
                        <span className="entry-gauge" aria-hidden="true">
                          <span style={{ "--fill": deadlineGauge(daysLeft(a)) } as CSSProperties} />
                        </span>
                        <strong>
                          {daysLeft(a) < 0
                            ? t("dashboard.overdueBy", { days: -daysLeft(a) })
                            : daysLeft(a) === 0
                              ? t("dashboard.dueToday")
                              : t("dashboard.dueIn", { days: daysLeft(a) })}
                        </strong>
                        <span>{t("dashboard.dueOn", { date: dateFmt.format(new Date(a.due)) })}</span>
                      </>
                    )}
                  </div>

                  <span className="entry-level">{t(`level.${a.level}`)}</span>

                  <div className="entry-action">
                    {a.status === "acknowledged" ? (
                      <span className={`stamp${a.id === doneId ? " stamp-fresh" : ""}`} role={a.id === doneId ? "status" : undefined}>
                        {t("alerts.acknowledged")}
                      </span>
                    ) : a.status === "resolved" ? (
                      <span className="entry-closed">{t("alerts.closed")}</span>
                    ) : mayAcknowledge ? (
                      <AcknowledgeForm
                        id={a.id}
                        locale={locale}
                        view={view}
                        level={level}
                        label={`${lotName(a)}, ${milestoneName(a.milestone)}`}
                      />
                    ) : (
                      <span className="entry-pending">{t("alerts.pending")}</span>
                    )}
                    {mayPrepare && a.status !== "resolved" && (
                      <PrepareDraft
                        action={prepareReminder}
                        fields={{ id: a.id }}
                        locale={locale}
                        label={t("prepare.reminder")}
                        ariaLabel={t("prepare.reminderFor", { what: `${lotName(a)}, ${milestoneName(a.milestone)}` })}
                      />
                    )}
                  </div>
                </div>

                <Link
                  className="entry-toggle"
                  href={registerHref(view, level, isOpen ? null : a.id)}
                  scroll={false}
                  aria-expanded={isOpen}
                >
                  {isOpen ? t("alerts.hideHistory") : t("alerts.showHistory")}
                </Link>

                {isOpen && history && (
                  <ol className="timeline" aria-label={t("alerts.historyOf", { what: lotName(a) })}>
                    {history.map((h) => (
                      <li key={h.id} className={`timeline-${h.action}`}>
                        <time dateTime={h.at}>{timeFmt.format(new Date(h.at))}</time>
                        <span className="timeline-what">
                          {t(`alerts.action.${h.action}`)}
                          <span className="timeline-who">{t(`alerts.actor.${user ? actor(h, user.id) : "staff"}`)}</span>
                        </span>
                        {h.note && <q className="timeline-note">{h.note}</q>}
                      </li>
                    ))}
                  </ol>
                )}
              </li>
            );
          })}
        </ol>
        </div>
      )}

      <p className="dashboard-foot">{t("alerts.foot")}</p>
    </div>
  );
}
