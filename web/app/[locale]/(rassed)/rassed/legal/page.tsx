import { getLocale, getTranslations } from "next-intl/server";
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
    <div className="register">
      <section className="register-head">
        <h2>{t("title")}</h2>
        <p className="register-lede">{t("lede")}</p>
      </section>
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
