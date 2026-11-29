"use server";

import { hasLocale } from "next-intl";
import { redirect } from "next/navigation";
import { routing } from "@/i18n/routing";
import { apiPost } from "@/lib/api";

export type InvitationState = {
  error: "missingToken" | "mismatch" | "expired" | "invalidInput" | "exists" | "unavailable" | null;
};

/** Redeem an invitation: the token, display name and password go to the API from the server, never from the browser. */
export async function accept(_previous: InvitationState, form: FormData): Promise<InvitationState> {
  const token = String(form.get("token") ?? "");
  const displayName = String(form.get("display_name") ?? "");
  const password = String(form.get("password") ?? "");
  const confirm = String(form.get("password_confirm") ?? "");
  const value = form.get("locale");
  const locale = hasLocale(routing.locales, value) ? value : routing.defaultLocale;

  if (!token) return { error: "missingToken" };
  if (password !== confirm) return { error: "mismatch" };

  const result = await apiPost<unknown>("/auth/invitations/accept", {
    token,
    display_name: displayName,
    password,
  });
  if (result.ok) redirect(`/${locale}/sign-in?invited=1`);
  if (result.status === 400) return { error: "expired" };
  if (result.status === 422) return { error: "invalidInput" };
  if (result.status === 409) return { error: "exists" };
  return { error: "unavailable" };
}
