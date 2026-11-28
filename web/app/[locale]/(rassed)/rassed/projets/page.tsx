import { getLocale, getTranslations } from "next-intl/server";
import "./drafts.css";
import { Link } from "@/i18n/navigation";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { DRAFT_STATUSES, canEdit, parseStatusFilter, parseTarget, targetHref, type Draft } from "@/lib/drafts";
import { currentUser } from "@/lib/session";
import { PrepareForm } from "./draft-forms";

/**
 * The drafts waiting for a person (#50): letters and opening documents filled by code, each marked « projet à
 * valider ». A person opens one, words what may be worded, then validates or discards it. Nothing is sent from Rassed.
 */
export default async function Drafts({ searchParams }: PageProps<"/[locale]/rassed/projets">) {
  const locale = await getLocale();
  const t = await getTranslations();
  const filter = parseStatusFilter((await searchParams).status);

  let drafts: Draft[];
  try {
    drafts = await apiGet<Draft[]>(filter === "all" ? "/drafts" : `/drafts?status=${filter}`);
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    const forbidden = error.status === 403;
    return (
      <section className="panel panel-empty" role="status">
        <h2>{forbidden ? t("drafts.forbiddenTitle") : t("dashboard.unavailableTitle")}</h2>
        <p>{forbidden ? t("drafts.forbiddenBody") : t("dashboard.unavailableBody")}</p>
      </section>
    );
  }
  const user = await currentUser();
  const dateFmt = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { dateStyle: "medium", timeZone: "UTC" });

  return (
    <div className="drafts">
      <header className="draft-pagehead">
        <h2>{t("drafts.title")}</h2>
        <p className="save-lede">{t("drafts.lede")}</p>
      </header>

      <nav className="drafts-filter" aria-label={t("drafts.filterLabel")}>
        {[...DRAFT_STATUSES, "all" as const].map((s) => (
          <Link key={s} href={s === "pending" ? "/rassed/projets" : `/rassed/projets?status=${s}`} aria-current={filter === s ? "page" : undefined}>
            {t(`drafts.filter.${s}`)}
          </Link>
        ))}
      </nav>

      {drafts.length === 0 ? (
        <section className="panel panel-empty" role="status">
          <p>{t(`drafts.empty.${filter}`)}</p>
        </section>
      ) : (
        <ul className="drafts-list">
          {drafts.map((d) => {
            const href = targetHref(parseTarget(d.target));
            return (
              <li key={d.id} className={`drafts-row draft-${d.status}`}>
                <span className={`draft-stamp stamp-${d.status}`}>{t(`drafts.status.${d.status}`)}</span>
                <Link href={`/rassed/projets/${d.id}`} className="drafts-title" lang={locale === "ar" ? "fr" : undefined}>
                  {d.title}
                </Link>
                <span className="drafts-meta">
                  {t(`drafts.kind.${d.kind}`)} · {dateFmt.format(new Date(d.created_at))} · v{d.version}
                  {href && (
                    <>
                      {" · "}
                      <Link href={href}>{t("drafts.openTarget")}</Link>
                    </>
                  )}
                </span>
              </li>
            );
          })}
        </ul>
      )}

      {canEdit(user?.roles ?? []) && (
        <section className="panel" aria-labelledby="drafts-prepare">
          <h3 id="drafts-prepare" className="drafts-h3">
            {t("drafts.prepareTitle")}
          </h3>
          <p className="draft-small">{t("drafts.prepareLede")}</p>
          <PrepareForm locale={locale} />
        </section>
      )}
      <p className="save-simulated">{t("drafts.nothingSent")}</p>
    </div>
  );
}
