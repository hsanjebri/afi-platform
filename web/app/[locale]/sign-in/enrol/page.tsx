import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getLocale, getTranslations } from "next-intl/server";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { LocaleSwitcher } from "@/components/locale-switcher";
import { Notice } from "@/components/notice";
import { routing } from "@/i18n/routing";
import { AuthUnavailable } from "@/lib/auth";
import { CHALLENGE_COOKIE } from "@/lib/auth/cookie";
import type { Enrolment } from "@/lib/auth/types";
import { backend } from "@/lib/session";
import { CodeForm } from "../code-form";
import { confirmEnrolment } from "../actions";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("signIn");
  return { title: t("enrolTitle") };
}

export default async function SignInEnrolPage({ searchParams }: PageProps<"/[locale]/sign-in/enrol">) {
  const current = await getLocale();
  const locale = hasLocale(routing.locales, current) ? current : routing.defaultLocale;
  const { next } = await searchParams;
  const wanted = typeof next === "string" ? next : "";
  const challenge = (await cookies()).get(CHALLENGE_COOKIE)?.value;
  if (!challenge) redirect(`/${locale}/sign-in`);

  const t = await getTranslations();
  let enrolment: Enrolment | null;
  try {
    enrolment = await backend().enrolment(challenge);
  } catch (error) {
    if (!(error instanceof AuthUnavailable)) throw error;
    return <Notice title={t("shell.unavailableTitle")} body={t("signIn.authenticatorUnavailable")} />;
  }
  if (!enrolment) redirect(`/${locale}/sign-in`);

  const groups = enrolment.secret.match(/.{1,4}/g) ?? [];
  return (
    <main className="sign-in">
      <div className="plot-card">
        <div className="plot-card-head">
          <span className="plot-card-org">{t("app.tagline")}</span>
          <LocaleSwitcher label={t("shell.language")} />
        </div>
        <h1>{t("signIn.enrolTitle")}</h1>
        <p className="muted">{t("signIn.enrolIntro")}</p>
        <p>{t("signIn.enrolKey")}</p>
        <p dir="ltr" style={{ fontFamily: "monospace", letterSpacing: "0.08em" }}>
          {groups.join(" ")}
        </p>
        <p>
          <a href={enrolment.otpauthUri}>{t("signIn.enrolOpenApp")}</a>
        </p>
        <CodeForm locale={locale} next={wanted} action={confirmEnrolment} submitLabel={t("signIn.codeSubmit")} />
      </div>
    </main>
  );
}
