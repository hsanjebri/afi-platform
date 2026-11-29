import { getTranslations } from "next-intl/server";
import { formatP95, statusTone, type ModuleAdminDetail } from "@/lib/admin-modules";
import { LevelForm } from "./level-form";

/** The last calls of one module: operation, outcome, duration and ids only; never arguments or results. */
export async function ModuleDetail({ detail }: { detail: ModuleAdminDetail }) {
  const t = await getTranslations("adminModules");
  const { row, recent } = detail;
  return (
    <section aria-labelledby="module-detail-title">
      <h2 id="module-detail-title">
        {row.module} <span className={`exec-status tone-${statusTone(row.status)}`}>{t(`statuses.${row.status}`)}</span>
      </h2>
      <p>
        {t("calls")}: {row.calls} · {t("errors")}: {row.errors} · {t("p95")}: {formatP95(row.p95_ms)}
      </p>
      <LevelForm module={row.module} current={row.log_level} />
      <h3>{t("lastCalls")}</h3>
      {recent.length === 0 ? (
        <p>{t("noCalls")}</p>
      ) : (
        <div className="exec-table-wrap">
          <table className="exec-table">
            <thead>
              <tr>
                <th>{t("operation")}</th>
                <th>{t("outcome")}</th>
                <th>{t("duration")}</th>
                <th>{t("endedAt")}</th>
                <th>{t("requestId")}</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((call, index) => (
                <tr key={`${call.ended_at}-${index}`}>
                  <td>{call.operation}</td>
                  <td>{call.outcome === "error" ? `${t("outcomes.error")} (${call.error_type ?? "?"})` : t(`outcomes.${call.outcome}`)}</td>
                  <td>{formatP95(call.duration_ms)}</td>
                  <td dir="ltr">{call.ended_at}</td>
                  <td dir="ltr">{call.request_id ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
