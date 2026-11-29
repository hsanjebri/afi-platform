"use client";

import { useActionState, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import type { PrepareState } from "@/app/[locale]/(rassed)/rassed/prepare-actions";

interface Props {
  /** The server action that asks the platform for the draft. */
  action: (previous: PrepareState, form: FormData) => Promise<PrepareState>;
  /** The form fields the action reads (the alert id, or the contract reference). */
  fields: Record<string, string | number>;
  locale: string;
  /** Button text, and its longer name for screen readers. */
  label: string;
  ariaLabel: string;
}

/**
 * Asking for a draft takes two steps: open, then confirm. The confirmation says the draft waits in Projets as
 * « projet à valider » and that nothing is sent. On success the person lands on the draft itself.
 */
export function PrepareDraft({ action, fields, locale, label, ariaLabel }: Props) {
  const t = useTranslations("prepare");
  const [open, setOpen] = useState(false);
  const [state, run, pending] = useActionState<PrepareState, FormData>(action, { error: null });
  const openerRef = useRef<HTMLButtonElement>(null);

  if (!open) {
    return (
      <button ref={openerRef} type="button" className="ack-open prep-open" aria-label={ariaLabel} onClick={() => setOpen(true)}>
        {label}
      </button>
    );
  }

  return (
    <form action={run} className="ack-confirm prep-confirm" aria-busy={pending}>
      {Object.entries(fields).map(([name, value]) => (
        <input key={name} type="hidden" name={name} value={value} />
      ))}
      <input type="hidden" name="locale" value={locale} />
      <p className="ack-explain">{t("explain")}</p>
      {state.error && (
        <p className="ack-error" role="alert">
          {t(`errors.${state.error}`)}
        </p>
      )}
      <div className="step-actions">
        <button type="submit" className="step-submit" disabled={pending}>
          {pending ? t("preparing") : t("confirm")}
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
