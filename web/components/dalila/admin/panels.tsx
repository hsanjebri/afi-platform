import type { ReactNode } from "react";
import type { AppLocale } from "@/i18n/routing";
import { formatDate } from "@/lib/format";
import {
  canUndoSynonym,
  keyState,
  maskKey,
  type EngineStatus,
  type KnowledgeEdit,
  type OntologySummary,
  type SiteKey,
  type SourceStatus,
  type Synonym,
} from "@/lib/dalila-admin";
import { undoKnowledgeEdit, undoSynonym, revokeKey } from "@/app/[locale]/(dalila)/dalila/admin/actions";
import { ConfirmForm } from "./confirm-form";
import { KeysForm } from "./keys-form";
import { KnowledgeForm } from "./knowledge-form";

export type T = (key: string, values?: Record<string, string | number>) => string;

export function LearningPanel({ rows, t }: { rows: Synonym[]; t: T }): ReactNode {
  return (
    <section data-testid="admin-learning">
      <p className="register-lede">{t("learning.lede")}</p>
      {rows.length === 0 ? (
        <p role="status">{t("learning.empty")}</p>
      ) : (
        <table className="data-table">
          <thead>
            <tr>
              <th>{t("learning.term")}</th><th>{t("learning.concept")}</th><th>{t("learning.status")}</th>
              <th>{t("learning.evidence")}</th><th />
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td dir="auto">{row.term}</td>
                <td>{`${row.concept.kind} ${row.concept.code}`}</td>
                <td>{t(`learning.statuses.${row.status}`)}</td>
                <td>{t("learning.evidenceValue", { conversations: row.conversations, dates: row.dates, consistency: row.consistency })}</td>
                <td>
                  {canUndoSynonym(row) && (
                    <ConfirmForm
                      action={undoSynonym}
                      fields={{ synonym_id: String(row.id) }}
                      openLabel={t("learning.undo")}
                      explain={t("learning.undoExplain", { term: row.term })}
                    />
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export function KnowledgePanel({ edits, t, locale }: { edits: KnowledgeEdit[]; t: T; locale: AppLocale }): ReactNode {
  return (
    <section data-testid="admin-knowledge">
      <p className="register-lede">{t("knowledge.lede")}</p>
      <KnowledgeForm />
      <h3>{t("knowledge.history")}</h3>
      {edits.length === 0 ? (
        <p role="status">{t("knowledge.empty")}</p>
      ) : (
        <ul className="admin-edits">
          {edits.map((edit) => (
            <li key={edit.edit_id}>
              <strong>{t("knowledge.entry", { id: edit.entry_id })}</strong>{" "}
              <span>{t("knowledge.when", { at: formatDate(edit.at, locale) })}</span>
              <p dir="auto">{edit.question}</p>
              <p dir="auto">{edit.answer}</p>
              {edit.undone ? (
                <em>{t("knowledge.undone")}</em>
              ) : (
                <ConfirmForm
                  action={undoKnowledgeEdit}
                  fields={{ edit_id: edit.edit_id }}
                  openLabel={t("knowledge.undo")}
                  explain={t("knowledge.undoExplain")}
                />
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function UrlsPanel({ rows, t }: { rows: SourceStatus[]; t: T }): ReactNode {
  return (
    <section data-testid="admin-urls">
      <p className="register-lede">{t("urls.lede")} <em>{t("readOnly")}</em></p>
      {rows.length === 0 ? (
        <p role="status">{t("urls.empty")}</p>
      ) : (
        <table className="data-table">
          <thead>
            <tr><th>{t("urls.title")}</th><th>{t("urls.url")}</th><th>{t("urls.state")}</th><th>{t("urls.failures")}</th></tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td dir="auto">{row.title}</td>
                <td dir="ltr">{row.url}</td>
                <td>{row.active ? `${row.retrieval_state}${row.last_http_status ? ` (${row.last_http_status})` : ""}` : t("urls.inactive")}</td>
                <td>{row.consecutive_failures}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export function EnginesPanel(
  { engines, languages, ontology, t }: { engines: EngineStatus[]; languages: string[]; ontology: OntologySummary | null; t: T },
): ReactNode {
  return (
    <section data-testid="admin-engines">
      <p className="register-lede">{t("engines.lede")} <em>{t("readOnly")}</em></p>
      <table className="data-table">
        <thead>
          <tr><th>{t("engines.task")}</th><th>{t("engines.model")}</th><th>{t("engines.provider")}</th><th>{t("engines.configured")}</th></tr>
        </thead>
        <tbody>
          {engines.map((row) => (
            <tr key={row.task}>
              <td dir="ltr">{row.task}</td><td dir="ltr">{row.model}</td><td>{row.provider}</td>
              <td>{row.configured ? t("yes") : t("no")}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h3>{t("engines.languages")}</h3>
      <p dir="ltr">{languages.join(", ")}</p>
      <h3>{t("engines.ontology")}</h3>
      {ontology === null || !ontology.loaded ? (
        <p role="status">{t("engines.ontologyNotLoaded")}</p>
      ) : (
        <p>{t("engines.ontologyValue", { classes: ontology.classes, individuals: ontology.individuals })}</p>
      )}
    </section>
  );
}

export function ChannelsPanel({ keys, canManage, t, locale }: { keys: SiteKey[]; canManage: boolean; t: T; locale: AppLocale }): ReactNode {
  return (
    <section data-testid="admin-channels">
      <p className="register-lede">{t("channels.lede")}</p>
      {canManage ? <KeysForm /> : <p className="admin-note" role="note">{t("channels.adminOnly")}</p>}
      {keys.length === 0 ? (
        <p role="status">{t("channels.empty")}</p>
      ) : (
        <table className="data-table">
          <thead>
            <tr><th>{t("channels.site")}</th><th>{t("channels.key")}</th><th>{t("channels.origins")}</th><th>{t("channels.status")}</th><th /></tr>
          </thead>
          <tbody>
            {keys.map((key) => (
              <tr key={key.key_id}>
                <td dir="auto">{key.site}</td>
                <td dir="ltr">{maskKey(`dlw_${key.key_id}_x`)}</td>
                <td dir="ltr">{key.allowed_origins.join(", ")}</td>
                <td>
                  {t(`channels.states.${keyState(key)}`)}
                  {key.revoked_at ? ` · ${formatDate(key.revoked_at, locale)}` : ""}
                </td>
                <td>
                  {canManage && keyState(key) === "active" && (
                    <ConfirmForm
                      action={revokeKey}
                      fields={{ key_id: key.key_id }}
                      openLabel={t("channels.revoke")}
                      explain={t("channels.revokeExplain", { site: key.site })}
                    />
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
