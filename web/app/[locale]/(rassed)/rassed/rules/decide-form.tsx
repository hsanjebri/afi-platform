"use client";

import { useActionState, useId } from "react";
import { useTranslations } from "next-intl";
import { MAX_REASON_LENGTH, type InternalAction } from "@/lib/internal-rules";
import { decide, type DecideState } from "./actions";

const initial: DecideState = { error: null, done: false };

/** One decision on one rule: a reason, then the button. Validating also sends the fingerprint the person reviewed. */
export function DecideForm({
  rule,
  action,
  fingerprint,
  locale,
}: {
  rule: string;
  action: InternalAction;
  fingerprint?: string;
  locale: string;
}) {
  const t = useTranslations("internalRules");
  const [state, run, pending] = useActionState(decide, initial);
  const reasonId = useId();
  return (
    <form action={run} className="internal-decide" aria-busy={pending}>
      <input type="hidden" name="rule" value={rule} />
      <input type="hidden" name="action" value={action} />
      <input type="hidden" name="locale" value={locale} />
      {fingerprint && <input type="hidden" name="fingerprint" value={fingerprint} />}
      <label htmlFor={reasonId}>{t("reason")}</label>
      <input id={reasonId} name="reason" required maxLength={MAX_REASON_LENGTH} />
      <button type="submit" disabled={pending}>
        {pending ? t("sending") : t(`action.${action}`)}
      </button>
      {state.error && (
        <p role="alert" className="internal-error">
          {t(`errors.${state.error}`)}
        </p>
      )}
    </form>
  );
}
