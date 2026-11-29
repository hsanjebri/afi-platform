"use client";

import { useActionState, useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { accept, type InvitationState } from "./actions";

const TOKEN = /^[A-Za-z0-9_-]{20,200}$/;

/** The invitation token held in a URL fragment (`#...`), or null when it is absent or malformed. */
export function tokenFromHash(hash: string): string | null {
  const value = hash.startsWith("#") ? hash.slice(1) : hash;
  return TOKEN.test(value) ? value : null;
}

/** A token once captured is never replaced: React Strict Mode runs the mount effect twice. */
export function nextToken(current: string | null, hash: string): string | null {
  return current ?? tokenFromHash(hash);
}

export function InvitationForm({ locale }: { locale: string }) {
  const t = useTranslations("invitation");
  const [token, setToken] = useState<string | null>(null);
  const [state, action, pending] = useActionState<InvitationState, FormData>(accept, { error: null });

  useEffect(() => {
    setToken((prev) => nextToken(prev, window.location.hash));
    // Clear the fragment only once a token was read from it; a second run finds it already gone.
    if (tokenFromHash(window.location.hash)) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
  }, []);

  const error = state.error ?? (token ? null : "missingToken");
  return (
    <form action={action} className="form">
      <input type="hidden" name="token" value={token ?? ""} />
      <input type="hidden" name="locale" value={locale} />
      <label>
        {t("displayName")}
        <input name="display_name" type="text" autoComplete="name" required maxLength={200} />
      </label>
      <label>
        {t("password")}
        <input name="password" type="password" autoComplete="new-password" required minLength={12} dir="ltr" />
      </label>
      <p className="muted">{t("passwordHint")}</p>
      <label>
        {t("passwordConfirm")}
        <input name="password_confirm" type="password" autoComplete="new-password" required minLength={12} dir="ltr" />
      </label>
      {error && (
        <p className="error" role="alert">
          {t(error)}
        </p>
      )}
      <button type="submit" className="button" disabled={pending || !token}>
        {pending ? t("pending") : t("submit")}
      </button>
    </form>
  );
}
