import { getLocale, getTranslations } from "next-intl/server";
import { ChannelsPanel, EnginesPanel, KnowledgePanel, LearningPanel, UrlsPanel } from "@/components/dalila/admin/panels";
import { Link } from "@/i18n/navigation";
import type { AppLocale } from "@/i18n/routing";
import { ApiUnavailable, apiGet } from "@/lib/api";
import {
  TABS,
  canManageKeys,
  parseTab,
  type EngineStatus,
  type KnowledgeEdit,
  type OntologySummary,
  type SiteKey,
  type SourceStatus,
  type Synonym,
} from "@/lib/dalila-admin";
import { currentUser } from "@/lib/session";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/** One section's data, or null when the API cannot answer: the page says so instead of failing whole. */
async function load<T>(path: string): Promise<T | null> {
  try {
    return await apiGet<T>(path);
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    return null;
  }
}

/**
 * The Dalila admin console: learning log with undo, knowledge editing, URL status, engines and languages, channels and
 * keys. Plain forms and tables: no model writes anything here. The console layout checks the session and the role, and
 * the API checks them again on every call.
 */
export default async function DalilaAdmin({ searchParams }: PageProps<"/[locale]/dalila/admin">) {
  const locale = (await getLocale()) as AppLocale;
  const t = (await getTranslations("dalilaAdmin")) as unknown as Translate;
  const tab = parseTab((await searchParams).tab);
  const user = await currentUser();

  let body;
  if (tab === "learning") {
    const rows = await load<Synonym[]>("/dalila/learning/synonyms?limit=100");
    body = rows === null ? null : <LearningPanel rows={rows} t={t} />;
  } else if (tab === "knowledge") {
    const edits = await load<KnowledgeEdit[]>("/dalila/knowledge/edits?limit=50");
    body = edits === null ? null : <KnowledgePanel edits={edits} t={t} locale={locale} />;
  } else if (tab === "urls") {
    const rows = await load<SourceStatus[]>("/dalila/sources");
    body = rows === null ? null : <UrlsPanel rows={rows} t={t} />;
  } else if (tab === "engines") {
    const [engines, languages, ontology] = await Promise.all([
      load<EngineStatus[]>("/inference/engines"),
      load<string[]>("/dalila/conversation/languages"),
      load<OntologySummary>("/dalila/ontology"),
    ]);
    body = engines === null || languages === null ? null : (
      <EnginesPanel engines={engines} languages={languages} ontology={ontology} t={t} />
    );
  } else {
    const keys = await load<SiteKey[]>("/dalila/widget/keys");
    body = keys === null ? null : (
      <ChannelsPanel keys={keys} canManage={canManageKeys(user?.roles ?? [])} t={t} locale={locale} />
    );
  }

  return (
    <div className="register" data-testid="dalila-admin" dir={locale === "ar" ? "rtl" : "ltr"} lang={locale}>
      <section className="register-head">
        <h2>{t("title")}</h2>
        <p className="register-lede">{t("lede")}</p>
        <nav aria-label={t("tabsLabel")}>
          <ul className="admin-tabs">
            {TABS.map((name) => (
              <li key={name}>
                <Link href={{ pathname: "/dalila/admin", query: { tab: name } }} aria-current={name === tab ? "page" : undefined}>
                  {t(`tabs.${name}`)}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      </section>
      {body ?? (
        <section className="panel panel-empty" role="status">
          <h2>{t("unavailableTitle")}</h2>
          <p>{t("unavailableBody")}</p>
        </section>
      )}
    </div>
  );
}
