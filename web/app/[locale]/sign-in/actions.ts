"use server";

import { hasLocale } from "next-intl";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { routing, type AppLocale } from "@/i18n/routing";
import { SESSION_COOKIE } from "@/lib/auth";
import { CHALLENGE_COOKIE } from "@/lib/auth/cookie";
import type { LoginResult } from "@/lib/auth/types";
import { landingPath } from "@/lib/landing";
import { backend } from "@/lib/session";

export type SignInState = {
  error: "invalid" | "unavailable" | "codeInvalid" | "challengeExpired" | "authenticatorUnavailable" | null;
};

function localeOf(form: FormData): AppLocale {
  const value = form.get("locale");
  return hasLocale(routing.locales, value) ? value : routing.defaultLocale;
}

export async function signIn(_previous: SignInState, form: FormData): Promise<SignInState> {
  const email = String(form.get("email") ?? "").trim();
  const password = String(form.get("password") ?? "");
  if (!email || !password) return { error: "invalid" };

  const result = await backend().login(email, password);
  if (result.kind === "challenge") {
    const jar = await cookies();
    const seconds = Math.floor((Date.parse(result.expiresAt) - Date.now()) / 1000);
    jar.set(CHALLENGE_COOKIE, result.challenge, {
      httpOnly: true,
      sameSite: "lax",
      secure: process.env.NODE_ENV === "production",
      path: "/",
      maxAge: Number.isFinite(seconds) ? Math.max(1, seconds) : 1,
    });
    const next = form.get("next");
    const query = typeof next === "string" && next ? `?next=${encodeURIComponent(next)}` : "";
    redirect(`/${localeOf(form)}/sign-in/${result.step}${query}`);
  }
  if (result.kind !== "ok") return { error: result.kind };
  return openSession(result, form);
}

async function openSession(result: Extract<LoginResult, { kind: "ok" }>, form: FormData): Promise<never> {
  (await cookies()).set(SESSION_COOKIE, result.token, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    path: "/",
  });
  redirect(landingPath(localeOf(form), result.user.roles, form.get("next")));
}

async function submitCode(
  form: FormData,
  call: (challenge: string, code: string) => Promise<LoginResult>,
): Promise<SignInState> {
  const jar = await cookies();
  const challenge = jar.get(CHALLENGE_COOKIE)?.value;
  if (!challenge) return { error: "challengeExpired" };
  const code = String(form.get("code") ?? "");
  const result = await call(challenge, code);
  if (result.kind === "ok") {
    jar.delete(CHALLENGE_COOKIE);
    return openSession(result, form);
  }
  if (result.kind === "invalid") return { error: "codeInvalid" };
  return { error: "unavailable" };
}

export async function verifyCode(_previous: SignInState, form: FormData): Promise<SignInState> {
  return submitCode(form, (challenge, code) => backend().verifyCode(challenge, code));
}

export async function confirmEnrolment(_previous: SignInState, form: FormData): Promise<SignInState> {
  return submitCode(form, (challenge, code) => backend().confirmEnrolment(challenge, code));
}

export async function signOut(form: FormData): Promise<void> {
  const jar = await cookies();
  const token = jar.get(SESSION_COOKIE)?.value;
  if (token) await backend().logout(token);
  jar.delete(SESSION_COOKIE);
  redirect(`/${localeOf(form)}/sign-in`);
}
