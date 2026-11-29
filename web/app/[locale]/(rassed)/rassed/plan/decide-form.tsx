"use client";

import { useActionState, useEffect, useId, useState } from "react";
import { useTranslations } from "next-intl";
import { PLAN_NOTE_MAX } from "@/lib/plan";
import { decidePlanLink, type PlanState } from "./actions";

type Choice = { plan: number | null } | null;

/**
 * Decide a tender's plan line: confirm the proposal, type another line number, or say there is none. The choice is
 * read back before it is sent; the API keeps every decision as history.
 */
export function PlanDecideForm({ n, proposed, locale }: { n: number; proposed: number | null; locale: string }) {
  const t = useTranslations("plan");
  const [choice, setChoice] = useState<Choice>(null);
  const [other, setOther] = useState("");
  const [note, setNote] = useState("");
  const [state, action, pending] = useActionState<PlanState, FormData>(decidePlanLink, { error: null });
  const otherId = useId();
  const noteId = useId();
  const otherNumber = /^\d{1,4}$/.test(other) && Number(other) > 0 ? Number(other) : null;

  useEffect(() => {
    if (state.error) setChoice(null);
  }, [state]);

  if (choice === null) {
    return (
      <div className="pm-decide">
        {proposed !== null && (
          <button type="button" className="rec-primary" onClick={() => setChoice({ plan: proposed })}>
            {t("confirmProposal", { plan: proposed })}
          </button>
        )}
        <span className="pm-other">
          <label htmlFor={otherId}>{t("otherLine")}</label>
          <input id={otherId} inputMode="numeric" value={other} onChange={(e) => setOther(e.target.value.trim())} placeholder="n°" dir="ltr" />
          <button type="button" className="rec-secondary" disabled={otherNumber === null} onClick={() => setChoice({ plan: otherNumber })}>
            {t("useLine")}
          </button>
        </span>
        <button type="button" className="rec-link" onClick={() => setChoice({ plan: null })}>
          {t("noLine")}
        </button>
        {state.error && (
          <p className="rec-error" role="alert">
            {t(`errors.${state.error}`)}
          </p>
        )}
      </div>
    );
  }

  return (
    <form action={action} className="rec-confirm" aria-busy={pending}>
      <input type="hidden" name="n" value={n} />
      <input type="hidden" name="plan_n" value={choice.plan === null ? "none" : choice.plan} />
      <input type="hidden" name="locale" value={locale} />
      <p>{choice.plan === null ? t("confirmNone", { n }) : t("confirmLink", { n, plan: choice.plan })}</p>
      <p className="rec-explain">{t("confirmExplain")}</p>
      <div className="rec-fields">
        <label htmlFor={noteId}>{t("noteLabel")}</label>
        <textarea id={noteId} name="note" rows={2} maxLength={PLAN_NOTE_MAX} value={note} onChange={(e) => setNote(e.target.value)} />
      </div>
      <div className="rec-actions">
        <button type="submit" className="rec-primary" disabled={pending}>
          {pending ? t("saving") : t("confirm")}
        </button>
        <button type="button" className="rec-link" disabled={pending} onClick={() => setChoice(null)}>
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}
