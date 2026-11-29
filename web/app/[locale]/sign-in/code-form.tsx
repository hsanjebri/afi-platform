"use client";

import { useActionState } from "react";
import { useTranslations } from "next-intl";
import type { SignInState } from "./actions";

export function CodeForm({
  locale,
  next,
  action,
  submitLabel,
}: {
  locale: string;
  next: string;
  action: (previous: SignInState, form: FormData) => Promise<SignInState>;
  submitLabel: string;
}) {
  const t = useTranslations("signIn");
  const [state, formAction, pending] = useActionState<SignInState, FormData>(action, { error: null });
  return (
    <form action={formAction} className="form">
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="next" value={next} />
      <label>
        {t("code")}
        <input
          name="code"
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={7}
          required
          dir="ltr"
        />
      </label>
      {state.error && (
        <p className="error" role="alert">
          {t(state.error)}
        </p>
      )}
      <button type="submit" className="button" disabled={pending}>
        {pending ? t("pending") : submitLabel}
      </button>
    </form>
  );
}
