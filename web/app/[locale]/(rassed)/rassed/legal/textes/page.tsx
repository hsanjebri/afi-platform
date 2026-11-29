import { getLocale, getTranslations } from "next-intl/server";
import { ConsoleIcon } from "@/components/console-icons";
import { Link } from "@/i18n/navigation";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { legalQuery, versionInForce, type ArticleLookup, type ArticleText, type LegalHit, type LegalText } from "@/lib/rassed-tools";

/** A read that may fail: 404 and 503 become a message on the page, never a crash. */
async function read<T>(path: string): Promise<{ data: T } | { status: number }> {
  try {
    return { data: await apiGet<T>(path) };
  } catch (error) {
    if (error instanceof ApiUnavailable) return { status: error.status ?? 0 };
    throw error;
  }
}

/**
 * The legal texts as published (proc_legal): every text with its versions, a verbatim search with the article
 * and version of each hit, and one article in French and Arabic side by side. Nothing is paraphrased here.
 */
export default async function LegalTexts({ searchParams }: PageProps<"/[locale]/rassed/legal/textes">) {
  const locale = (await getLocale()) as "fr" | "ar";
  const t = await getTranslations("legalTexts");
  const query = legalQuery(await searchParams);
  const today = new Date().toISOString().slice(0, 10);
  const dateFmt = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { dateStyle: "medium", timeZone: "UTC" });
  const date = (iso: string) => dateFmt.format(new Date(`${iso.slice(0, 10)}T00:00:00Z`));
  const rank = (r: string) => (t.has(`rank.${r}`) ? t(`rank.${r}`) : r);

  const texts = await read<LegalText[]>("/legal/texts");
  const list = "data" in texts ? texts.data : [];

  let hits: { data: LegalHit[] } | { status: number } | null = null;
  let article: { data: ArticleLookup } | { status: number } | null = null;
  if (query.mode === "search") {
    const q = new URLSearchParams({ q: query.q, k: "10" });
    if (query.textId) q.set("text_id", query.textId);
    if (query.allVersions) q.set("all_versions", "true");
    hits = await read<LegalHit[]>(`/legal/search?${q.toString()}`);
  }
  if (query.mode === "article") {
    const path = `/legal/texts/${encodeURIComponent(query.textId)}/articles/${encodeURIComponent(query.article)}`;
    article = await read<ArticleLookup>(query.version ? `${path}?version=${encodeURIComponent(query.version)}` : path);
  }

  const articleBody = (a: ArticleText | null, lang: "fr" | "ar") =>
    a === null ? (
      <p className="crec-muted">{t("missingLanguage")}</p>
    ) : (
      <>
        <h4 lang={lang} dir={lang === "ar" ? "rtl" : "ltr"}>
          {a.heading || a.title}
        </h4>
        <div className="law-text" lang={lang} dir={lang === "ar" ? "rtl" : "ltr"}>
          {a.text.split(/\n{2,}/).map((para, i) => (
            <p key={i}>{para}</p>
          ))}
        </div>
        {a.source_url && (
          <a href={a.source_url} className="law-source" target="_blank" rel="noreferrer noopener">
            {t("source")}
          </a>
        )}
      </>
    );

  return (
    <div className="law">
      <Link href="/rassed/legal" className="save-back">
        {t("back")}
      </Link>
      <header className="legal-bar">
        <span className="legal-bar-icon" aria-hidden="true">
          <ConsoleIcon name="legal" size={20} />
        </span>
        <div>
          <h2>{t("title")}</h2>
          <p>{t("lede")}</p>
        </div>
      </header>

      <form className="panel law-search" method="get" role="search">
        <label htmlFor="law-q">{t("searchLabel")}</label>
        <div className="law-search-row">
          <input
            id="law-q"
            name="q"
            type="search"
            defaultValue={query.mode === "search" ? query.q : ""}
            placeholder={t("searchPlaceholder")}
            maxLength={300}
            required
          />
          <button type="submit" className="button">
            {t("search")}
          </button>
        </div>
        <div className="law-search-options">
          <label>
            <input type="checkbox" name="all" value="1" defaultChecked={query.mode === "search" && query.allVersions} />
            {t("allVersions")}
          </label>
          {list.length > 1 && (
            <label>
              {t("inText")}
              <select name="text" defaultValue={query.mode === "search" ? (query.textId ?? "") : ""}>
                <option value="">—</option>
                {list.map((x) => (
                  <option key={x.text_id} value={x.text_id}>
                    {x.text_id}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
      </form>

      {article && (
        <section className="panel law-article" aria-labelledby="law-article-title">
          {"data" in article ? (
            <>
              <div className="law-article-head">
                <h3 id="law-article-title">{t("articleTitle", { article: article.data.article })}</h3>
                <p className="crec-muted">
                  {rank(article.data.rank)} · {article.data.text_id} · {t("version", { version: article.data.version, date: date(article.data.effective_date) })}
                </p>
                {article.data.fictitious && <span className="sample-tag">{t("fictitious")}</span>}
              </div>
              <div className="law-columns">
                <div>
                  <p className="law-lang">{t("frText")}</p>
                  {articleBody(article.data.fr, "fr")}
                </div>
                <div>
                  <p className="law-lang">{t("arText")}</p>
                  {articleBody(article.data.ar, "ar")}
                </div>
              </div>
            </>
          ) : (
            <p role="alert">{article.status === 404 ? t("notFound") : t("unavailable")}</p>
          )}
        </section>
      )}

      {hits && (
        <section className="panel law-hits" aria-labelledby="law-hits-title">
          {"data" in hits ? (
            <>
              <h3 id="law-hits-title">{t("results", { count: hits.data.length, q: query.mode === "search" ? query.q : "" })}</h3>
              {hits.data.length === 0 ? (
                <p className="crec-muted">{t("noResultsBody")}</p>
              ) : (
                <ol className="law-hit-list">
                  {hits.data.map((h) => (
                    <li key={`${h.text_id}-${h.article}-${h.version}-${h.language}`}>
                      <Link
                        href={{ pathname: "/rassed/legal/textes", query: { text: h.text_id, article: h.article, version: h.version } }}
                        className="law-hit-title"
                      >
                        {t("hit", { article: h.article })}
                        {h.heading && <span lang={h.language}> · {h.heading}</span>}
                      </Link>
                      <p className="law-hit-excerpt" lang={h.language} dir={h.language === "ar" ? "rtl" : "ltr"}>
                        {h.excerpt}
                      </p>
                      <p className="crec-muted">
                        {rank(h.rank)} · {h.text_id} · {t("version", { version: h.version, date: date(h.effective_date) })}
                        {h.fictitious && ` · ${t("fictitious")}`}
                      </p>
                    </li>
                  ))}
                </ol>
              )}
            </>
          ) : (
            <p role="alert">{t("unavailable")}</p>
          )}
        </section>
      )}

      <section className="panel law-texts" aria-labelledby="law-texts-title">
        <h3 id="law-texts-title">{t("textsTitle")}</h3>
        {"status" in texts ? (
          <p role="alert">{t("unavailable")}</p>
        ) : list.length === 0 ? (
          <div className="law-empty">
            <p>
              <strong>{t("noTexts")}</strong>
            </p>
            <p className="crec-muted">{t("noTextsBody")}</p>
            <Link href="/rassed/legal" className="exec-tool-link">
              {t("toAssistant")}
            </Link>
          </div>
        ) : (
          <ul className="law-text-list">
            {list.map((x) => {
              const current = versionInForce(x, today);
              const next = x.versions.filter((v) => v.effective_date > today).sort((a, b) => a.effective_date.localeCompare(b.effective_date))[0];
              return (
                <li key={x.text_id}>
                  <div className="law-text-head">
                    <span className="law-rank">{rank(x.rank)}</span>
                    <strong>{current?.label || x.text_id}</strong>
                    <span className="crec-muted">{t("versions", { count: x.versions.length })}</span>
                  </div>
                  <p className="crec-muted">
                    {current ? t("inForce", { date: date(current.effective_date) }) : next ? t("notYet", { date: date(next.effective_date) }) : ""}
                    {current?.fictitious && ` · ${t("fictitious")}`}
                  </p>
                  <form method="get" className="law-open">
                    <input type="hidden" name="text" value={x.text_id} />
                    {current && <input type="hidden" name="version" value={current.version} />}
                    <label>
                      {t("articleLabel")}
                      <input name="article" placeholder={t("articlePlaceholder")} maxLength={40} required />
                    </label>
                    <button type="submit" className="ack-open">
                      {t("open")}
                    </button>
                  </form>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
