import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getLocale, getTranslations } from "next-intl/server";
import { LocaleSwitcher } from "@/components/locale-switcher";
import { routing } from "@/i18n/routing";
import { InvitationForm } from "./invitation-form";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("invitation");
  return { title: t("title") };
}

/** Public page (no session): the invitee opens the link from the e-mail and chooses a password. */
export default async function InvitationPage() {
  const current = await getLocale();
  const locale = hasLocale(routing.locales, current) ? current : routing.defaultLocale;
  const t = await getTranslations();
  return (
    <main className="sign-in" data-testid="invitation-page">
      <div className="plot-card">
        <div className="plot-card-head">
          <span className="plot-card-org">{t("app.tagline")}</span>
          <LocaleSwitcher label={t("shell.language")} />
        </div>
        <h1>{t("invitation.title")}</h1>
        <p className="muted">{t("invitation.intro")}</p>
        <InvitationForm locale={locale} />
      </div>
    </main>
  );
}
