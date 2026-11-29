import { getTranslations } from "next-intl/server";
import { ModuleDetail } from "@/components/admin/module-detail";
import { ModuleTable } from "@/components/admin/module-table";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { failingCount, parseModuleName, type ModuleAdminDetail, type ModuleAdminList } from "@/lib/admin-modules";

/** Per-module health for the super administrator: calls, errors, p95 and log level of the API process (#22). */
export default async function ModulesPage({ searchParams }: PageProps<"/[locale]/admin/modules">) {
  const t = await getTranslations("adminModules");
  const query = await searchParams;
  const selected = parseModuleName(Array.isArray(query.module) ? query.module[0] : query.module);

  let list: ModuleAdminList;
  let detail: ModuleAdminDetail | null = null;
  try {
    list = await apiGet<ModuleAdminList>("/admin/modules");
    if (selected) detail = await apiGet<ModuleAdminDetail>(`/admin/modules/${selected}?limit=50`);
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    return (
      <>
        <h1>{t("title")}</h1>
        <p role="alert">{t("unavailable")}</p>
      </>
    );
  }
  const failing = failingCount(list.rows);
  return (
    <>
      <h1>{t("title")}</h1>
      <p>{t("scope")}</p>
      <p role="status">{failing > 0 ? t("failingCount", { count: failing }) : t("noneFailing")}</p>
      <ModuleTable rows={list.rows} selected={selected} />
      {detail ? <ModuleDetail detail={detail} /> : null}
    </>
  );
}
