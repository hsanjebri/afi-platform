"use client";

import { useActionState, useId, useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { issueKey } from "@/app/[locale]/(dalila)/dalila/admin/actions";
import { INITIAL } from "@/lib/dalila-admin";
import { maskKey } from "@/lib/dalila-admin";

/**
 * Issuing a key. The full key is in the state of this form only: it is shown once, with a note that it will not come
 * back, and the "I copied it" button drops it from the screen for good (what stays is the masked form).
 */
export function KeysForm(): ReactNode {
  const t = useTranslations("dalilaAdmin");
  const [state, action, pending] = useActionState(issueKey, INITIAL);
  const [dismissed, setDismissed] = useState<string | null>(null);
  const ids = { site: useId(), origins: useId(), limit: useId() };
  const issued = state.issued ?? null;
  const shown = issued !== null && dismissed !== issued.key;
  return (
    <div>
      {issued !== null && shown && (
        <section className="admin-secret" role="alert" data-testid="issued-key">
          <p>{t("channels.secretOnce")}</p>
          <code>{issued.key}</code>
          <button type="button" onClick={() => setDismissed(issued.key)}>{t("channels.copied")}</button>
        </section>
      )}
      {issued !== null && !shown && (
        <p role="status" data-testid="issued-key-masked">{t("channels.issuedMasked", { key: maskKey(issued.key) })}</p>
      )}
      <form action={action} className="admin-form" aria-busy={pending}>
        <label htmlFor={ids.site}>{t("channels.site")}</label>
        <input id={ids.site} name="site" maxLength={200} required />
        <label htmlFor={ids.origins}>{t("channels.origins")}</label>
        <textarea id={ids.origins} name="origins" rows={3} placeholder="https://www.example.tn" required />
        <label htmlFor={ids.limit}>{t("channels.rateLimit")}</label>
        <input id={ids.limit} name="rate_limit" inputMode="numeric" pattern="[0-9]*" />
        {state.error && <p role="alert">{t(`errors.${state.error}`)}</p>}
        <button type="submit" disabled={pending}>{t("channels.issue")}</button>
      </form>
    </div>
  );
}
