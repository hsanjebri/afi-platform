"use client";

import { useActionState, useId, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { MAX_TEXT_LENGTH } from "@/lib/drafts";
import { decideDraft, editDraft, prepareOpening, type DraftState } from "./actions";

const initial: DraftState = { error: null };

/** The wording fields of a pending draft, as one form; computed facts are shown beside it, read-only. */
export function EditForm({ id, locale, fields }: { id: number; locale: string; fields: { key: string; label: string; value: string }[] }) {
  const t = useTranslations("drafts");
  const [state, action, pending] = useActionState(editDraft, initial);
  const noteId = useId();
  return (
    <form action={action} className="draft-edit" aria-busy={pending}>
      <input type="hidden" name="id" value={id} />
      <input type="hidden" name="locale" value={locale} />
      {fields.map((f) => (
        <label key={f.key} className="draft-field">
          <span>{f.label}</span>
          <textarea name={`field:${f.key}`} defaultValue={f.value} rows={f.key === "extra_paragraph" || f.key === "observations" ? 4 : 1} maxLength={MAX_TEXT_LENGTH} lang="fr" />
        </label>
      ))}
      <label className="draft-field" htmlFor={noteId}>
        <span>{t("editNote")}</span>
      </label>
      <input id={noteId} name="note" maxLength={MAX_TEXT_LENGTH} className="draft-note" />
      {state.error && (
        <p className="draft-error" role="alert">
          {t(`errors.${state.error}`)}
        </p>
      )}
      <div className="draft-actions">
        <button type="submit" className="draft-btn" disabled={pending}>
          {pending ? t("saving") : t("save")}
        </button>
      </div>
    </form>
  );
}

/** Validate or discard, each in two moves: choose, then confirm with an optional note. */
export function DecideForm({ id, locale, title }: { id: number; locale: string; title: string }) {
  const t = useTranslations("drafts");
  const [choice, setChoice] = useState<"validate" | "discard" | null>(null);
  const [state, action, pending] = useActionState(decideDraft, initial);
  const noteId = useId();
  const firstRef = useRef<HTMLButtonElement>(null);

  if (choice === null) {
    return (
      <div className="draft-decide">
        <button ref={firstRef} type="button" className="draft-primary" onClick={() => setChoice("validate")}>
          {t("validate")}
        </button>
        <button type="button" className="draft-btn draft-discard" onClick={() => setChoice("discard")}>
          {t("discard")}
        </button>
      </div>
    );
  }
  return (
    <form action={action} className="draft-confirm" aria-busy={pending}>
      <input type="hidden" name="id" value={id} />
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="decision" value={choice} />
      <p className="draft-confirm-text" role="status">
        {t(choice === "validate" ? "confirmValidate" : "confirmDiscard", { title })}
      </p>
      <p className="draft-explain">{t(choice === "validate" ? "validateExplain" : "discardExplain")}</p>
      <label htmlFor={noteId}>{t("decisionNote")}</label>
      <textarea id={noteId} name="note" rows={2} maxLength={MAX_TEXT_LENGTH} />
      {state.error && (
        <p className="draft-error" role="alert">
          {t(`errors.${state.error}`)}
        </p>
      )}
      <div className="draft-actions">
        <button type="submit" className="draft-primary" disabled={pending}>
          {pending ? t("deciding") : t(choice === "validate" ? "confirmValidateButton" : "confirmDiscardButton")}
        </button>
        <button type="button" className="draft-link" disabled={pending} onClick={() => setChoice(null)}>
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}

/** Prepare an opening checklist or opening minutes for a tender number; code fills it, a person reviews it. */
export function PrepareForm({ locale }: { locale: string }) {
  const t = useTranslations("drafts");
  const [state, action, pending] = useActionState(prepareOpening, initial);
  const nId = useId();
  const kindId = useId();
  return (
    <form action={action} className="draft-prepare" aria-busy={pending}>
      <input type="hidden" name="locale" value={locale} />
      <label htmlFor={kindId}>{t("prepareKind")}</label>
      <select id={kindId} name="kind" defaultValue="opening_checklist">
        <option value="opening_checklist">{t("kind.opening_checklist")}</option>
        <option value="opening_minutes">{t("kind.opening_minutes")}</option>
      </select>
      <label htmlFor={nId}>{t("prepareTender")}</label>
      <input id={nId} name="n" inputMode="numeric" pattern="\d{1,6}" required size={6} />
      <button type="submit" className="draft-btn" disabled={pending}>
        {pending ? t("preparing") : t("prepare")}
      </button>
      {state.error && (
        <p className="draft-error" role="alert">
          {t(`errors.${state.error}`)}
        </p>
      )}
    </form>
  );
}
