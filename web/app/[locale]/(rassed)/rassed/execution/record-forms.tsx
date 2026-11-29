"use client";

import { useActionState, useEffect, useId, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { ConsoleIcon } from "@/components/console-icons";
import { DELIVERY_NOTE_MAX } from "@/lib/execution-records";
import { preparePenaltyLetter, recordDelivery, type DeliveryState, type LetterState } from "./actions";

/**
 * Recording a delivery takes two moves: choose the date, then confirm what will be written, read back in words.
 * The API recomputes the penalty; nothing is sent to anyone.
 */
export function DeliveryForm({ contractRef, locale, today }: { contractRef: string; locale: string; today: string }) {
  const t = useTranslations("execution.records");
  const [open, setOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [delivered, setDelivered] = useState(today);
  const [note, setNote] = useState("");
  const [state, action, pending] = useActionState<DeliveryState, FormData>(recordDelivery, { error: null });
  const dateId = useId();
  const noteId = useId();
  const dateRef = useRef<HTMLInputElement>(null);
  const openerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (open && !confirming) dateRef.current?.focus();
  }, [open, confirming]);
  useEffect(() => {
    if (state.error) setConfirming(false);
  }, [state]);

  if (!open) {
    return (
      <button ref={openerRef} type="button" className="rec-open" onClick={() => setOpen(true)}>
        <ConsoleIcon name="calendar" size={18} />
        {t("recordDelivery")}
      </button>
    );
  }

  const close = () => {
    setOpen(false);
    setConfirming(false);
    requestAnimationFrame(() => openerRef.current?.focus());
  };
  const dateText = delivered
    ? new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { dateStyle: "long", timeZone: "UTC" }).format(
        new Date(`${delivered}T00:00:00Z`),
      )
    : "";

  return (
    <form action={action} className="rec-form" aria-busy={pending}>
      <input type="hidden" name="ref" value={contractRef} />
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="delivered" value={delivered} />
      <input type="hidden" name="note" value={note} />

      {!confirming ? (
        <>
          <div className="rec-fields">
            <label htmlFor={dateId}>{t("deliveredLabel")}</label>
            <input
              id={dateId}
              ref={dateRef}
              type="date"
              value={delivered}
              max={today}
              required
              onChange={(e) => setDelivered(e.target.value)}
            />
            <label htmlFor={noteId}>{t("noteLabel")}</label>
            <textarea
              id={noteId}
              rows={2}
              maxLength={DELIVERY_NOTE_MAX}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder={t("notePlaceholder")}
            />
          </div>
          {state.error && (
            <p className="rec-error" role="alert">
              {t(`errors.${state.error}`)}
            </p>
          )}
          <div className="rec-actions">
            <button type="button" className="rec-primary" disabled={!delivered || delivered > today} onClick={() => setConfirming(true)}>
              {t("review")}
            </button>
            <button type="button" className="rec-link" onClick={close}>
              {t("cancel")}
            </button>
          </div>
        </>
      ) : (
        <div className="rec-confirm" role="group" aria-label={t("confirmTitle")}>
          <p>{t("confirmText", { ref: contractRef, date: dateText })}</p>
          {note.trim() && <p className="rec-confirm-note">« {note.trim()} »</p>}
          <p className="rec-explain">{t("confirmExplain")}</p>
          <div className="rec-actions">
            <button type="submit" className="rec-primary" disabled={pending}>
              {pending ? t("saving") : t("confirm")}
            </button>
            <button type="button" className="rec-link" disabled={pending} onClick={() => setConfirming(false)}>
              {t("back")}
            </button>
          </div>
        </div>
      )}
    </form>
  );
}

/** Prepare the penalty letter: a draft « projet à valider » that a person then validates or discards. */
export function PenaltyLetterButton({ contractRef, locale }: { contractRef: string; locale: string }) {
  const t = useTranslations("execution.records");
  const [state, action, pending] = useActionState<LetterState, FormData>(preparePenaltyLetter, { error: null });
  return (
    <form action={action} className="rec-letter" aria-busy={pending}>
      <input type="hidden" name="ref" value={contractRef} />
      <input type="hidden" name="locale" value={locale} />
      <button type="submit" className="rec-secondary" disabled={pending}>
        <ConsoleIcon name="contract" size={18} />
        {pending ? t("preparing") : t("prepareLetter")}
      </button>
      <span className="rec-explain">{t("letterExplain")}</span>
      {state.error && (
        <p className="rec-error" role="alert">
          {t(`errors.${state.error}`)}
        </p>
      )}
    </form>
  );
}
