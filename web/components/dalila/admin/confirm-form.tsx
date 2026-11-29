"use client";

import { useActionState, useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { INITIAL, type ActionState } from "@/lib/dalila-admin";

interface Props {
  action: (previous: ActionState, form: FormData) => Promise<ActionState>;
  /** Hidden fields sent with the confirmation (the id of what is undone or revoked). */
  fields: Record<string, string>;
  openLabel: string;
  /** What will happen, in plain words, shown before the second click (BF18: the person decides). */
  explain: string;
}

/** Undo and revoke take two steps: open, then confirm. The API records who did it from the session. */
export function ConfirmForm({ action, fields, openLabel, explain }: Props): ReactNode {
  const t = useTranslations("dalilaAdmin");
  const [open, setOpen] = useState(false);
  const [state, formAction, pending] = useActionState(action, INITIAL);
  if (state.done) return <span className="admin-done" role="status">{t("done")}</span>;
  if (!open) {
    return (
      <button type="button" className="admin-open" onClick={() => setOpen(true)}>
        {openLabel}
      </button>
    );
  }
  return (
    <form action={formAction} className="admin-confirm" aria-busy={pending}>
      {Object.entries(fields).map(([name, value]) => (
        <input key={name} type="hidden" name={name} value={value} />
      ))}
      <p>{explain}</p>
      {state.error && <p role="alert">{t(`errors.${state.error}`)}</p>}
      <button type="submit" disabled={pending}>{t("confirm")}</button>
      <button type="button" onClick={() => setOpen(false)}>{t("keep")}</button>
    </form>
  );
}
