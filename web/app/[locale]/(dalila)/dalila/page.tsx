import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { Conversation } from "@/components/dalila/conversation";
import { routing } from "@/i18n/routing";

/** Dalila's guided conversation: a public screen, no session needed. */
export default async function Dalila({ params }: { params: Promise<{ locale: string }> }) {
  const { locale: raw } = await params;
  const locale = hasLocale(routing.locales, raw) ? raw : routing.defaultLocale;
  const t = await getTranslations("dalila.conversation");

  return (
    <div className="register" data-testid="dalila-page">
      <section className="register-head">
        <h2>{t("title")}</h2>
        <p className="register-lede">{t("lede")}</p>
      </section>
      <Conversation locale={locale} />
    </div>
  );
}
