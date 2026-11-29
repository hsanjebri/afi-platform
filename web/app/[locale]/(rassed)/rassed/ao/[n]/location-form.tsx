"use client";

import { useActionState, useEffect, useId, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { LOCATION_FIELD_MAX, LOCATION_NOTE_MAX } from "@/lib/rassed-tools";
import { saveLocation, type LocationState } from "./record-actions";

interface Props {
  n: number;
  locale: string;
  initial: { zone: string; governorate: string; directorate: string };
  /** Values already used on other tenders, offered as suggestions. */
  known: { zone: string[]; governorate: string[]; directorate: string[] };
}

const FIELDS = ["zone", "governorate", "directorate"] as const;

/** Validating a tender's location: fill in, then confirm in words. The earlier validations stay in the history. */
export function LocationForm({ n, locale, initial, known }: Props) {
  const t = useTranslations("location");
  const [open, setOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [values, setValues] = useState(initial);
  const [note, setNote] = useState("");
  const [state, action, pending] = useActionState<LocationState, FormData>(saveLocation, { error: null });
  const base = useId();
  const firstRef = useRef<HTMLInputElement>(null);
  const openerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (open && !confirming) firstRef.current?.focus();
  }, [open, confirming]);
  useEffect(() => {
    if (state.error) setConfirming(false);
  }, [state]);

  if (!open) {
    return (
      <button ref={openerRef} type="button" className="step-open" aria-label={t("editFor", { n })} onClick={() => setOpen(true)}>
        {t("edit")}
      </button>
    );
  }

  const place = FIELDS.map((f) => values[f].trim()).filter(Boolean).join(", ");
  const close = () => {
    setOpen(false);
    setConfirming(false);
    requestAnimationFrame(() => openerRef.current?.focus());
  };

  return (
    <form action={action} className="step-form" aria-busy={pending}>
      <input type="hidden" name="n" value={n} />
      <input type="hidden" name="locale" value={locale} />
      {!confirming ? (
        <>
          <div className="crec-fields">
            {FIELDS.map((f, i) => (
              <div key={f} className="crec-field">
                <label htmlFor={`${base}-${f}`}>{t(f)}</label>
                <input
                  id={`${base}-${f}`}
                  ref={i === 0 ? firstRef : undefined}
                  list={`${base}-${f}-list`}
                  value={values[f]}
                  maxLength={LOCATION_FIELD_MAX}
                  onChange={(e) => setValues((v) => ({ ...v, [f]: e.target.value }))}
                />
                <datalist id={`${base}-${f}-list`}>
                  {known[f].map((v) => (
                    <option key={v} value={v} />
                  ))}
                </datalist>
              </div>
            ))}
          </div>
          <div className="crec-field">
            <label htmlFor={`${base}-note`}>{t("note")}</label>
            <textarea id={`${base}-note`} rows={2} maxLength={LOCATION_NOTE_MAX} value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
          {state.error && (
            <p className="step-error" role="alert">
              {t(`errors.${state.error}`)}
            </p>
          )}
          <div className="step-actions">
            <button type="button" className="step-next" disabled={place === ""} onClick={() => setConfirming(true)}>
              {t("review")}
            </button>
            <button type="button" className="button-link" onClick={close}>
              {t("cancel")}
            </button>
          </div>
        </>
      ) : (
        <>
          {FIELDS.map((f) => (
            <input key={f} type="hidden" name={f} value={values[f]} />
          ))}
          <input type="hidden" name="note" value={note} />
          <p className="step-confirm-text" role="status">
            {t("confirmText", { place })}
          </p>
          <p className="step-explain">{t("confirmExplain")}</p>
          <div className="step-actions">
            <button type="submit" className="step-submit" disabled={pending}>
              {pending ? t("saving") : t("confirm")}
            </button>
            <button type="button" className="button-link" disabled={pending} onClick={() => setConfirming(false)}>
              {t("back")}
            </button>
          </div>
        </>
      )}
    </form>
  );
}
