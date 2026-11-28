"use client";

import { useActionState, useEffect, useId, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { EVENT_STEPS, NOTE_MAX, type EventStep } from "@/lib/tender-file";
import { recordStep, type StepState } from "./actions";

interface Props {
  n: number;
  lotId: string;
  locale: string;
  /** What the lot is, read out with the button so each one is distinct for screen readers. */
  label: string;
  suggested: EventStep;
  /** The dates already recorded, by step: choosing one of these is a correction and needs a note. */
  recorded: Partial<Record<EventStep, string>>;
  today: string;
}

/**
 * Recording a step takes two moves: fill the step and the date, then confirm what will be written. The
 * confirmation repeats both in words; the API recomputes the status and deadlines. Nothing is sent to anyone.
 */
export function RecordStepForm({ n, lotId, locale, label, suggested, recorded, today }: Props) {
  const t = useTranslations("tender");
  const tStep = useTranslations("tender.step");
  const [open, setOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [step, setStep] = useState<EventStep>(suggested);
  const [on, setOn] = useState(today);
  const [note, setNote] = useState("");
  const [state, action, pending] = useActionState<StepState, FormData>(recordStep, { error: null });
  const stepId = useId();
  const dateId = useId();
  const noteId = useId();
  const firstRef = useRef<HTMLSelectElement>(null);
  const openerRef = useRef<HTMLButtonElement>(null);
  const correction = recorded[step] !== undefined;

  useEffect(() => {
    if (open && !confirming) firstRef.current?.focus();
  }, [open, confirming]);
  useEffect(() => {
    if (state.error) setConfirming(false);
  }, [state]);

  if (!open) {
    return (
      <button
        ref={openerRef}
        type="button"
        className="step-open"
        aria-label={t("recordFor", { what: label })}
        onClick={() => setOpen(true)}
      >
        {t("record")}
      </button>
    );
  }

  const close = () => {
    setOpen(false);
    setConfirming(false);
    requestAnimationFrame(() => openerRef.current?.focus());
  };
  const dateText = on ? new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { dateStyle: "long", timeZone: "UTC" }).format(new Date(`${on}T00:00:00Z`)) : "";
  const noteMissing = correction && note.trim() === "";

  return (
    <form action={action} className="step-form" aria-busy={pending}>
      <input type="hidden" name="n" value={n} />
      <input type="hidden" name="lot" value={lotId} />
      <input type="hidden" name="locale" value={locale} />
      {correction && <input type="hidden" name="correction" value="true" />}

      {!confirming ? (
        <>
          <div className="step-fields">
            <label htmlFor={stepId}>{t("stepLabel")}</label>
            <select id={stepId} ref={firstRef} name="step" value={step} onChange={(e) => setStep(e.target.value as EventStep)}>
              {EVENT_STEPS.map((s) => (
                <option key={s} value={s}>
                  {tStep(s)}
                  {recorded[s] ? ` (${t("alreadyRecorded")})` : ""}
                </option>
              ))}
            </select>
            <label htmlFor={dateId}>{t("dateLabel")}</label>
            <input id={dateId} type="date" name="on" value={on} max={today} required onChange={(e) => setOn(e.target.value)} />
            {correction && (
              <>
                <label htmlFor={noteId}>{t("noteRequired")}</label>
                <textarea
                  id={noteId}
                  name="note"
                  rows={2}
                  maxLength={NOTE_MAX}
                  value={note}
                  required
                  onChange={(e) => setNote(e.target.value)}
                  placeholder={t("notePlaceholder")}
                />
              </>
            )}
          </div>
          {correction && <p className="step-explain">{t("correctionExplain", { date: recorded[step] ?? "" })}</p>}
          {state.error && (
            <p className="step-error" role="alert">
              {t(`errors.${state.error}`)}
            </p>
          )}
          <div className="step-actions">
            <button type="button" className="step-next" disabled={!on || noteMissing} onClick={() => setConfirming(true)}>
              {t("review")}
            </button>
            <button type="button" className="button-link" onClick={close}>
              {t("cancel")}
            </button>
          </div>
        </>
      ) : (
        <>
          <input type="hidden" name="step" value={step} />
          <input type="hidden" name="on" value={on} />
          {correction && <input type="hidden" name="note" value={note} />}
          <p className="step-confirm-text" role="status">
            {t(correction ? "confirmCorrection" : "confirmText", { step: tStep(step), date: dateText, lot: label })}
          </p>
          <p className="step-explain">{t("confirmExplain")}</p>
          <div className="step-actions">
            <button type="submit" className="step-submit" disabled={pending}>
              {pending ? t("recording") : t("confirm")}
            </button>
            <button type="button" className="button-link" disabled={pending} onClick={() => setConfirming(false)}>
              {t("edit")}
            </button>
          </div>
        </>
      )}
    </form>
  );
}
