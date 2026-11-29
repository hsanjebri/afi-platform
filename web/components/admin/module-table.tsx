import { getTranslations } from "next-intl/server";
import { Link } from "@/i18n/navigation";
import { formatP95, sortRows, statusTone, type ModuleAdminRow } from "@/lib/admin-modules";

/** One row per module, failing first. The status comes from the API; this only displays it. */
export async function ModuleTable({ rows, selected }: { rows: ModuleAdminRow[]; selected: string | null }) {
  const t = await getTranslations("adminModules");
  return (
    <div className="exec-table-wrap">
      <table className="exec-table">
        <thead>
          <tr>
            <th>{t("module")}</th>
            <th>{t("status")}</th>
            <th>{t("calls")}</th>
            <th>{t("errors")}</th>
            <th>{t("p95")}</th>
            <th>{t("logLevel")}</th>
          </tr>
        </thead>
        <tbody>
          {sortRows(rows).map((row) => (
            <tr key={row.module} aria-current={row.module === selected ? "true" : undefined}>
              <td>
                <Link href={{ pathname: "/admin/modules", query: { module: row.module } }}>{row.module}</Link>
              </td>
              <td>
                <span className={`exec-status tone-${statusTone(row.status)}`}>{t(`statuses.${row.status}`)}</span>
              </td>
              <td>{row.calls}</td>
              <td>{row.errors}</td>
              <td>{formatP95(row.p95_ms)}</td>
              <td>{row.log_level}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
