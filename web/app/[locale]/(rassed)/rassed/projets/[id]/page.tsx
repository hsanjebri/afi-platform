import { localiseDays } from "@/components/rassed/briefing-reply";
import { getLocale, getTranslations } from "next-intl/server";
import "../drafts.css";
import { Link } from "@/i18n/navigation";
import { ApiUnavailable, apiGet } from "@/lib/api";
import {
  canDecide,
  canEdit,
  computedEntries,
  sourceText,
  editableFields,
  parseDraftId,
  parseTarget,
  targetHref,
  valueLines,
  type DraftWithHistory,
} from "@/lib/drafts";
import { currentUser } from "@/lib/session";
import { DecideForm, EditForm } from "../draft-forms";

/** One draft: its computed facts, the wording a person may change, the history, and the decision. */
export default async function DraftDetail({ params, searchParams }: PageProps<"/[locale]/rassed/projets/[id]">) {
  const locale = await getLocale();
  const t = await getTranslations();
  const id = parseDraftId((await params).id);
  const done = (await searchParams).done;

  const fail = (title: string, body: string) => (
    <div className="drafts">
      <Link href="/rassed/projets" className="save-back">
        {t("drafts.back")}
      </Link>
      <section className="panel panel-empty" role="status">
        <h2>{title}</h2>
        <p>{body}</p>
      </section>
    </div>
  );
  if (id === null) return fail(t("drafts.notFoundTitle"), t("drafts.notFoundBody"));

  let data: DraftWithHistory;
  try {
    data = await apiGet<DraftWithHistory>(`/drafts/${id}`);
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    if (error.status === 404) return fail(t("drafts.notFoundTitle"), t("drafts.notFoundBody"));
    if (error.status === 403) return fail(t("drafts.forbiddenTitle"), t("drafts.forbiddenBody"));
    return fail(t("dashboard.unavailableTitle"), t("dashboard.unavailableBody"));
  }
  const { draft, history } = data;
  const user = await currentUser();
  const roles = user?.roles ?? [];
  const pending = draft.status === "pending";
  const fr = locale === "ar" ? "fr" : undefined;
  const label = (key: string) => (t.has(`drafts.field.${key}`) ? t(`drafts.field.${key}`) : key);
  const when = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { dateStyle: "medium", timeStyle: "short", hourCycle: "h23" });
  const href = targetHref(parseTarget(draft.target));
  const doneKey = typeof done === "string" && ["edited", "validated", "discarded", "prepared"].includes(done) ? done : null;

  return (
    <div className="drafts">
      <Link href="/rassed/projets" className="save-back">
        {t("drafts.back")}
      </Link>

      <header className="draft-head">
        <span className={`draft-stamp stamp-${draft.status}`}>{t(`drafts.status.${draft.status}`)}</span>
        <h2 lang={fr}>{draft.title}</h2>
        <p className="draft-meta">
          {t(`drafts.kind.${draft.kind}`)} · v{draft.version}
          {href && (
            <>
              {" · "}
              <Link href={href}>{t("drafts.openTarget")}</Link>
            </>
          )}
        </p>
        {doneKey && (
          <p className="draft-done" role="status">
            {t(`drafts.done.${doneKey}`)}
          </p>
        )}
      </header>

      <div className="draft-grid">
        <section className="panel" aria-labelledby="draft-facts">
          <h3 id="draft-facts" className="drafts-h3">
            {t("drafts.factsTitle")}
          </h3>
          <dl className="draft-facts">
            {computedEntries(draft).map(([key, value]) => {
              const lines =
                key === "source" && typeof value === "string"
                  ? [sourceText(value, locale === "ar" ? "ar" : "fr")]
                  : key === "days_left" && typeof value === "number"
                    ? [value < 0 ? t("drafts.overdueDays", { days: -value }) : value === 0 ? t("drafts.dueToday") : t("drafts.daysLeftValue", { days: value })]
                    : valueLines(value).map((l) => localiseDays(l, locale === "ar" ? "ar" : "fr"));
              return (
                <div key={key}>
                  <dt>{label(key)}</dt>
                  <dd lang={fr} dir={fr ? "auto" : undefined}>
                    {lines.length === 0 ? (
                      <span className="draft-blank">{t("drafts.blank")}</span>
                    ) : lines.length === 1 ? (
                      lines[0]
                    ) : (
                      <ul>
                        {lines.map((l, i) => (
                          <li key={i}>{l}</li>
                        ))}
                      </ul>
                    )}
                  </dd>
                </div>
              );
            })}
          </dl>
          <p className="draft-small">{t("drafts.factsNote")}</p>
        </section>

        <section className="panel" aria-labelledby="draft-wording">
          <h3 id="draft-wording" className="drafts-h3">
            {t("drafts.wordingTitle")}
          </h3>
          {pending && canEdit(roles) ? (
            <EditForm
              id={draft.id}
              locale={locale}
              fields={editableFields(draft.kind).map((key) => ({
                key,
                label: label(key),
                value: typeof draft.fields[key] === "string" ? (draft.fields[key] as string) : "",
              }))}
            />
          ) : (
            <dl className="draft-facts">
              {editableFields(draft.kind).map((key) => (
                <div key={key}>
                  <dt>{label(key)}</dt>
                  <dd lang={fr} dir={fr ? "auto" : undefined}>{valueLines(draft.fields[key])[0] ?? <span className="draft-blank">{t("drafts.blank")}</span>}</dd>
                </div>
              ))}
            </dl>
          )}
          <a className="draft-download" href={`/${locale}/rassed/projets/${draft.id}/document`}>
            {t("drafts.download")}
          </a>
        </section>
      </div>

      <section className="panel" aria-labelledby="draft-decision">
        <h3 id="draft-decision" className="drafts-h3">
          {t("drafts.decisionTitle")}
        </h3>
        {pending ? (
          canDecide(roles) ? (
            <DecideForm id={draft.id} locale={locale} title={draft.title} />
          ) : (
            <p className="draft-small">{t("drafts.cannotDecide")}</p>
          )
        ) : (
          <p>
            {t(`drafts.decided.${draft.status}`, {
              by: draft.decided_by ?? "—",
              at: draft.decided_at ? when.format(new Date(draft.decided_at)) : "—",
            })}
            {draft.decision_note && <span className="draft-log-note"> {draft.decision_note}</span>}
          </p>
        )}
        <p className="draft-small">{t("drafts.nothingSent")}</p>
      </section>

      <details className="draft-log panel">
        <summary>{t("drafts.historyTitle", { count: history.length })}</summary>
        <ol>
          {history.map((e, i) => (
            <li key={`${e.id ?? i}-${e.at}`}>
              <span className="draft-log-what">
                {t(`drafts.action.${e.action}`)} · v{e.version}
              </span>
              <span className="draft-log-meta">
                {when.format(new Date(e.at))} · {e.actor ?? t("drafts.system")}
              </span>
              {e.note && <span className="draft-log-note">{e.note}</span>}
            </li>
          ))}
        </ol>
      </details>
    </div>
  );
}
