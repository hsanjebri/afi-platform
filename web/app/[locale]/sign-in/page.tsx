import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getLocale, getTranslations } from "next-intl/server";
import { redirect } from "next/navigation";
import { Counter } from "@/components/counter";
import { LocaleSwitcher } from "@/components/locale-switcher";
import { ParcelPlan } from "@/components/parcel-plan";
import { Wordmark } from "@/components/wordmark";
import { routing } from "@/i18n/routing";
import { AuthUnavailable } from "@/lib/auth";
import { DEV_ACCOUNTS } from "@/lib/auth/dev";
import { landingPath } from "@/lib/landing";
import { SHOWN_FACTS } from "@/lib/rule-facts";
import { currentUser } from "@/lib/session";
import { SignInForm } from "./sign-in-form";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("signIn");
  return { title: t("title") };
}

export default async function SignInPage({ searchParams }: PageProps<"/[locale]/sign-in">) {
  const current = await getLocale();
  const locale = hasLocale(routing.locales, current) ? current : routing.defaultLocale;
  const { next, invited } = await searchParams;
  const wanted = typeof next === "string" ? next : "";

  const user = await currentUser().catch((error: unknown) => {
    if (error instanceof AuthUnavailable) return null;
    throw error;
  });
  if (user) redirect(landingPath(locale, user.roles, wanted));

  const t = await getTranslations();
  const list = new Intl.ListFormat(locale, { type: "conjunction" });
  const dev = process.env.AUTH_MODE === "dev" && process.env.NODE_ENV !== "production";
  return (
    <main className="sign-in">
      <ParcelPlan />
      <section className="sign-in-hero">
        <Wordmark locale={locale} />
        <p className="sign-in-pitch">{t("signIn.pitch")}</p>
        <dl className="facts">
          {SHOWN_FACTS.map((f) => (
            <div key={f.key} className="fact">
              <dt>
                <Counter value={f.value} locale={locale} />
                <span className="fact-unit">{t(`facts.${f.unit}`)}</span>
              </dt>
              <dd>{t(`facts.${f.key}`)}</dd>
            </div>
          ))}
        </dl>
      </section>
      <div className="plot-card">
        <div className="plot-card-head">
          <span className="plot-card-org">{t("app.tagline")}</span>
          <LocaleSwitcher label={t("shell.language")} />
        </div>
        <h1>{t("signIn.title")}</h1>
        <p className="muted">{t("signIn.intro")}</p>
        {invited === "1" && <p role="status">{t("signIn.invited")}</p>}
        <SignInForm locale={locale} next={wanted} />
        {dev && (
          <aside className="dev-accounts">
            <h2>{t("signIn.devTitle")}</h2>
            <p>{t("signIn.devBody")}</p>
            <dl>
              {DEV_ACCOUNTS.map((a) => (
                <div key={a.email}>
                  <dt dir="ltr">{a.email}</dt>
                  <dd>{list.format(a.roles.map((r) => t(`roles.${r}`)))}</dd>
                </div>
              ))}
            </dl>
          </aside>
        )}
      </div>
    </main>
  );
}
