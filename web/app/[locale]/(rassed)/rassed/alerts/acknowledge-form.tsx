"use client";

import { useActionState, useEffect, useId, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { NOTE_MAX } from "@/lib/alerts";
import { acknowledge, type AcknowledgeState } from "./actions";

interface Props {
  id: number;
  locale: string;
  view: string;
  level: string | null;
  /** Which page the person returns to after acknowledging; read server-side against a whitelist. */
  register?: "alerts" | "integrity";
  /** What the alert is, read out with the action so each button is distinct for screen readers. */
  label: string;
}

/**
 * Acknowledging takes two steps: open, then confirm. The confirmation says plainly that nothing is
 * sent; the API records the acknowledgement under the signed-in person.
 */
export function AcknowledgeForm({ id, locale, view, level, register = "alerts", label }: Props) {
  const t = useTranslations("alerts");
  const [open, setOpen] = useState(false);
  const [state, action, pending] = useActionState<AcknowledgeState, FormData>(acknowledge, { error: null });
  const noteId = useId();
  const noteRef = useRef<HTMLTextAreaElement>(null);
  const openerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (open) noteRef.current?.focus();
  }, [open]);

  if (!open) {
    return (
      <button
        ref={openerRef}
        type="button"
        className="ack-open"
        aria-label={t("acknowledgeFor", { what: label })}
        onClick={() => setOpen(true)}
      >
        {t("acknowledge")}
      </button>
    );
  }

  return (
    <form action={action} className="ack-confirm" aria-busy={pending}>
      <input type="hidden" name="id" value={id} />
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="view" value={view} />
      {level && <input type="hidden" name="level" value={level} />}
      <input type="hidden" name="register" value={register} />
      <p className="ack-explain">{t("acknowledgeExplain")}</p>
      <label htmlFor={noteId}>{t("noteLabel")}</label>
      <textarea id={noteId} ref={noteRef} name="note" rows={2} maxLength={NOTE_MAX} placeholder={t("notePlaceholder")} />
      {state.error && (
        <p className="ack-error" role="alert">
          {t(`errors.${state.error}`)}
        </p>
      )}
      <div className="ack-actions">
        <button type="submit" className="ack-submit" disabled={pending}>
          {pending ? t("acknowledging") : t("acknowledgeConfirm")}
        </button>
        <button
          type="button"
          className="button-link"
          disabled={pending}
          onClick={() => {
            setOpen(false);
            requestAnimationFrame(() => openerRef.current?.focus());
          }}
        >
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}
