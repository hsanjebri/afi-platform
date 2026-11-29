"use client";

import { useActionState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import type { SignInEvent } from "@/lib/admin";
import { invite, type InviteState } from "./actions";

export function InviteForm({ roles }: { roles: readonly string[] }) {
  const t = useTranslations("admin");
  const tRoles = useTranslations("roles");
  const [state, action, pending] = useActionState<InviteState, FormData>(invite, { error: null, result: null });
  const delivery = state.result?.delivery;
  return (
    <form action={action} className="form">
      <label>
        {t("email")}
        <input name="email" type="email" autoComplete="off" required dir="ltr" />
      </label>
      <fieldset>
        <legend>{t("roles")}</legend>
        {roles.map((role) => (
          <label key={role}>
            <input type="checkbox" name="roles" value={role} /> {tRoles(role)}
          </label>
        ))}
      </fieldset>
      {state.error && (
        <p className="error" role="alert">
          {t(state.error)}
        </p>
      )}
      {delivery && (
        <p role="status" data-testid="invite-result">
          {t(delivery === "sent" ? "sent" : delivery === "failed" ? "failed" : "notConfigured")}
        </p>
      )}
      {state.result?.link && (
        <label>
          {t("linkFallback")}
          <input readOnly value={state.result.link} dir="ltr" data-testid="invite-link" />
        </label>
      )}
      <button type="submit" className="button" disabled={pending}>
        {pending ? t("pending") : t("submit")}
      </button>
    </form>
  );
}

/** The sign-in log table. Shows who tried and the outcome; the log holds no typed value. */
export function SignInLog({ events }: { events: readonly SignInEvent[] }) {
  const t = useTranslations("admin");
  const format = useFormatter();
  if (events.length === 0) return <p>{t("signInsEmpty")}</p>;
  return (
    <table className="exec-table">
      <thead>
        <tr>
          <th>{t("at")}</th>
          <th>{t("account")}</th>
          <th>{t("outcome")}</th>
        </tr>
      </thead>
      <tbody>
        {events.map((event) => (
          <tr key={event.id}>
            <td>{format.dateTime(new Date(event.at), { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" })}</td>
            <td dir="ltr">{event.email ?? t("unknownAccount")}</td>
            <td>
              {t(`outcomes.${event.outcome}`)}
              {event.account_locked && <span className="exec-badge"> {t("locked")}</span>}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
