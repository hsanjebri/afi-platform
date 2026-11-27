"use server";

import { hasLocale } from "next-intl";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { routing, type AppLocale } from "@/i18n/routing";
import { SESSION_COOKIE } from "@/lib/auth";
import { landingPath } from "@/lib/landing";
import { backend } from "@/lib/session";

export type SignInState = { error: "invalid" | "unavailable" | null };

function localeOf(form: FormData): AppLocale {
  const value = form.get("locale");
  return hasLocale(routing.locales, value) ? value : routing.defaultLocale;
}

export async function signIn(_previous: SignInState, form: FormData): Promise<SignInState> {
  const email = String(form.get("email") ?? "").trim();
  const password = String(form.get("password") ?? "");
  if (!email || !password) return { error: "invalid" };

  const result = await backend().login(email, password);
  if (result.kind !== "ok") return { error: result.kind };

  (await cookies()).set(SESSION_COOKIE, result.token, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    path: "/",
  });
  redirect(landingPath(localeOf(form), result.user.roles, form.get("next")));
}

export async function signOut(form: FormData): Promise<void> {
  const jar = await cookies();
  const token = jar.get(SESSION_COOKIE)?.value;
  if (token) await backend().logout(token);
  jar.delete(SESSION_COOKIE);
  redirect(`/${localeOf(form)}/sign-in`);
}
