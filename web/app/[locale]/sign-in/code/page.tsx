import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getLocale, getTranslations } from "next-intl/server";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { LocaleSwitcher } from "@/components/locale-switcher";
import { routing } from "@/i18n/routing";
import { CHALLENGE_COOKIE } from "@/lib/auth/cookie";
import { CodeForm } from "../code-form";
import { verifyCode } from "../actions";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("signIn");
  return { title: t("codeTitle") };
}

export default async function SignInCodePage({ searchParams }: PageProps<"/[locale]/sign-in/code">) {
  const current = await getLocale();
  const locale = hasLocale(routing.locales, current) ? current : routing.defaultLocale;
  const { next } = await searchParams;
  const wanted = typeof next === "string" ? next : "";
  if (!(await cookies()).get(CHALLENGE_COOKIE)?.value) redirect(`/${locale}/sign-in`);

  const t = await getTranslations();
  return (
    <main className="sign-in">
      <div className="plot-card">
        <div className="plot-card-head">
          <span className="plot-card-org">{t("app.tagline")}</span>
          <LocaleSwitcher label={t("shell.language")} />
        </div>
        <h1>{t("signIn.codeTitle")}</h1>
        <p className="muted">{t("signIn.codeIntro")}</p>
        <CodeForm locale={locale} next={wanted} action={verifyCode} submitLabel={t("signIn.codeSubmit")} />
      </div>
    </main>
  );
}
