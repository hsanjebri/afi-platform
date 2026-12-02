import { getLocale, getTranslations } from "next-intl/server";
import { EvaluationTableView } from "@/components/rassed/evaluation-table";
import { Link } from "@/i18n/navigation";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { canReadEvaluation, type EvaluationTable } from "@/lib/evaluation";
import { direction } from "@/lib/locale";
import { parseTender } from "@/lib/save";
import { currentUser } from "@/lib/session";
import { lotsOf, type FileLot } from "@/lib/tender-file";

/** A read that may be refused (403) or fail: the lot then shows without its table. */
async function optional<T>(path: string): Promise<T | null> {
  try {
    return await apiGet<T>(path);
  } catch (error) {
    if (error instanceof ApiUnavailable) return null;
    throw error;
  }
}

/**
 * The offers of a tender's lots side by side, for the evaluation committee. Rassed prepares the table; it never
 * ranks or proposes an offer: the decision belongs to the committee.
 */
export default async function EvaluationPage({ params }: PageProps<"/[locale]/rassed/ao/[n]">) {
  const locale = await getLocale();
  const t = await getTranslations("evaluation");
  const tAll = await getTranslations();
  const n = parseTender((await params).n);
  const dir = direction(locale as "fr" | "ar");

  const back = (
    <Link href={n === null ? "/rassed" : `/rassed/ao/${n}`} className="save-back">
      {t("back")}
    </Link>
  );
  const fail = (title: string, body: string) => (
    <div className="tfile" dir={dir}>
      {back}
      <section className="panel panel-empty" role="status">
        <h2>{title}</h2>
        <p>{body}</p>
      </section>
    </div>
  );
  if (n === null) return fail(tAll("save.notFoundTitle"), tAll("save.notFoundBody"));

  const user = await currentUser();
  if (!canReadEvaluation(user?.roles ?? [])) return fail(t("refusedTitle"), t("refusedBody"));

  let all: FileLot[];
  try {
    all = await apiGet<FileLot[]>("/tenders");
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    return fail(tAll("dashboard.unavailableTitle"), tAll("dashboard.unavailableBody"));
  }
  const lots = lotsOf(all, n);
  if (lots.length === 0) return fail(tAll("save.notFoundTitle"), tAll("save.notFoundBody"));

  const tables = await Promise.all(lots.map((l) => optional<EvaluationTable>(`/lots/${encodeURIComponent(l.id)}/evaluation`)));
  const translate = (key: string, values?: Record<string, number | string>) => t(key as never, values as never) as string;

  return (
    <div className="tfile" dir={dir}>
      {back}
      <header className="tfile-head">
        <h2>{t("title", { n })}</h2>
      </header>
      {lots.map((lot, i) => {
        const table = tables[i];
        return table ? (
          <EvaluationTableView key={lot.id} table={table} t={translate} />
        ) : (
          <section key={lot.id} className="panel panel-empty" role="status">
            <p>{t("unavailable", { lot: lot.id })}</p>
          </section>
        );
      })}
    </div>
  );
}
