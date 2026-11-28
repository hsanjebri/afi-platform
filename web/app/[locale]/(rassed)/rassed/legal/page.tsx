import { getLocale, getTranslations } from "next-intl/server";
import { ConsoleIcon } from "@/components/console-icons";
import { canAsk } from "@/lib/assistant";
import { currentUser } from "@/lib/session";
import { AskForm } from "./ask-form";

/** The legal assistant: answers are code-written sentences with their label, article and version. */
export default async function LegalAssistant() {
  const locale = await getLocale();
  const t = await getTranslations("assistant");
  const user = await currentUser();
  const allowed = user !== null && canAsk(user.roles);

  return (
    <div className="legal">
      <header className="panel legal-hero">
        <span className="legal-hero-icon" aria-hidden="true">
          <ConsoleIcon name="legal" size={28} />
        </span>
        <div>
          <h2>{t("title")}</h2>
          <p>{t("lede")}</p>
        </div>
      </header>
      {allowed ? (
        <AskForm locale={locale} />
      ) : (
        <section className="panel panel-empty" role="status">
          <p>{t("notAllowed")}</p>
        </section>
      )}
    </div>
  );
}
