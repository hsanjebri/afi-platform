import { getLocale, getTranslations } from "next-intl/server";
import { ConsoleIcon } from "@/components/console-icons";
import { Link } from "@/i18n/navigation";
import { ApiUnavailable, apiGet } from "@/lib/api";
import {
  PLAN_FILTERS,
  canDecidePlan,
  filterMatches,
  isPlanReport,
  monthLabel,
  parsePlanFilter,
  planCounts,
  worstDelay,
  type PlanMatch,
  type PlanMatchReport,
} from "@/lib/plan";
import { currentUser } from "@/lib/session";
import { PlanDecideForm } from "./decide-form";

/**
 * Annual plan versus tracking table (#52): the plan line each tender carries out, proposed by code (type, zone,
 * title, amount) until a person confirms it, and the planned versus actual month of each step.
 */
export default async function Plan({ searchParams }: PageProps<"/[locale]/rassed/plan">) {
  const locale = (await getLocale()) as "fr" | "ar";
  const t = await getTranslations("plan");
  const params = await searchParams;
  const filter = parsePlanFilter(params.filter);
  const done = typeof params.done === "string" && /^\d+$/.test(params.done) ? Number(params.done) : null;
  const user = await currentUser();
  const canDecide = user !== null && canDecidePlan(user.roles);

  let report: PlanMatchReport;
  let objects = new Map<number, string>();
  try {
    const data = await apiGet<unknown>("/plan/matching");
    if (!isPlanReport(data)) throw new ApiUnavailable("bad plan report");
    report = data;
    const lots = await apiGet<{ n: number; object: string | null }[]>("/tenders").catch(() => []);
    objects = new Map(lots.filter((l) => l.object).map((l) => [l.n, l.object as string]));
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    const forbidden = error.status === 403;
    return (
      <section className="panel panel-empty" role="status">
        <h2>{forbidden ? t("forbiddenTitle") : t("unavailableTitle")}</h2>
        <p>{forbidden ? t("forbiddenBody") : t("unavailableBody")}</p>
      </section>
    );
  }

  const counts = planCounts(report);
  const rows = filterMatches(report.tenders, filter).sort((a, b) => a.n - b.n);
  const kpis = [
    { key: "tracked", n: counts.tracked, tone: "navy" },
    { key: "confirmed", n: counts.confirmed, tone: "green" },
    { key: "toDecide", n: counts.toDecide, tone: "orange" },
    { key: "orphanLines", n: report.unmatched_plan_lines.length, tone: "red" },
  ] as const;

  return (
    <div className="pm">
      <header className="watch-head">
        <span className="watch-head-icon" aria-hidden="true">
          <ConsoleIcon name="calendar" size={26} />
        </span>
        <div>
          <h2>{t("title")}</h2>
          <p>{t("lede")}</p>
        </div>
      </header>

      <ul className="pm-kpis">
        {kpis.map((k) => (
          <li key={k.key} className={`tone-${k.tone}`}>
            <strong>{k.n}</strong>
            <span>{t(`kpi.${k.key}`)}</span>
          </li>
        ))}
      </ul>

      {done !== null && (
        <p className="rec-done" role="status">
          <ConsoleIcon name="ok" size={18} /> {t("done", { n: done })}
        </p>
      )}

      <nav className="drafts-filter watch-filter" aria-label={t("filterLabel")}>
        {PLAN_FILTERS.map((f) => (
          <Link key={f} href={{ pathname: "/rassed/plan", query: f === "to_decide" ? {} : { filter: f } }} aria-current={f === filter ? "page" : undefined}>
            {t(`filter.${f}`)}
          </Link>
        ))}
      </nav>

      {rows.length === 0 ? (
        <section className="panel watch-empty" role="status">
          <h3>{t(filter === "to_decide" ? "emptyToDecide" : "empty")}</h3>
        </section>
      ) : (
        <ol className="pm-list">
          {rows.map((m) => (
            <Row key={m.n} m={m} object={objects.get(m.n)} t={t} locale={locale} canDecide={canDecide} />
          ))}
        </ol>
      )}

      {report.unmatched_plan_lines.length > 0 && (
        <section className="panel pm-orphans" aria-labelledby="plan-orphans">
          <h3 id="plan-orphans">{t("orphansTitle")}</h3>
          <p className="muted">{t("orphansLede")}</p>
          <ul>
            {report.unmatched_plan_lines.map((l) => (
              <li key={l.plan_n}>
                <span className="pm-line-n">{t("line", { plan: l.plan_n })}</span>
                <span lang="ar" dir="auto">
                  {l.object}
                </span>
                <span className="muted">
                  {t.has(`kind.${l.kind}`) ? t(`kind.${l.kind}`) : l.kind}
                  {l.zone ? ` · ${l.zone}` : ""}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <p className="watch-foot">
        <ConsoleIcon name="info" size={16} /> {t("foot", { n: report.consultations_excluded })}
      </p>
    </div>
  );
}

type T = Awaited<ReturnType<typeof getTranslations<"plan">>>;

function Row({ m, object, t, locale, canDecide }: { m: PlanMatch; object?: string; t: T; locale: string; canDecide: boolean }) {
  const delay = worstDelay(m);
  const statusKey = m.decided_by_person ? (m.plan_n === null ? "none" : "confirmed") : m.status;
  return (
    <li id={`plan-${m.n}`} className={`panel pm-row status-${statusKey}`}>
      <div className="pm-row-head">
        <Link href={`/rassed/ao/${m.n}`} className="pm-ao">
          {t("tender", { n: m.n })}
        </Link>
        <span className="pm-arrow" aria-hidden="true">
          →
        </span>
        <span className="pm-line">
          {m.plan_n !== null ? t("line", { plan: m.plan_n }) : t("noLineShort")}
          {m.score !== null && !m.decided_by_person && <span className="pm-score">{t("score", { v: Math.round(m.score * 100) })}</span>}
        </span>
        <span className={`watch-status status-${statusKey}`}>{t(`status.${statusKey}`)}</span>
        {delay !== null && delay > 0 && <span className="pm-delay">{t("delay", { n: delay })}</span>}
      </div>
      {object && (
        <p className="pm-object" lang="ar" dir="auto">
          {object}
        </p>
      )}
      <p className="pm-meta">
        {t.has(`kind.${m.kind}`) ? t(`kind.${m.kind}`) : m.kind}
        {m.zone ? ` · ${m.zone}` : ""}
        {m.reason && t.has(`reason.${m.reason}`) && ` · ${t(`reason.${m.reason}`)}`}
      </p>

      {m.steps.length > 0 && (
        <details className="pm-steps">
          <summary>{t("stepsTitle")}</summary>
          <table className="rec-table">
            <thead>
              <tr>
                <th scope="col">{t("step")}</th>
                <th scope="col">{t("planned")}</th>
                <th scope="col">{t("actual")}</th>
                <th scope="col">{t("gap")}</th>
              </tr>
            </thead>
            <tbody>
              {m.steps.map((s) => (
                <tr key={s.step}>
                  <td>{t.has(`stepName.${s.step}`) ? t(`stepName.${s.step}`) : s.step}</td>
                  <td>{monthLabel(s.planned, locale)}</td>
                  <td>{s.tracked_step === null ? <span className="muted">{t("notTracked")}</span> : monthLabel(s.actual, locale)}</td>
                  <td className={(s.months_late ?? 0) > 0 ? "pm-late" : undefined}>
                    {s.months_late === null ? "—" : s.months_late > 0 ? t("monthsLate", { n: s.months_late }) : t("onTime")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}

      {!m.decided_by_person && canDecide && <PlanDecideForm n={m.n} proposed={m.plan_n} locale={locale} />}
      {!m.decided_by_person && !canDecide && <p className="muted watch-wait">{t("waitsForOfficer")}</p>}
    </li>
  );
}
