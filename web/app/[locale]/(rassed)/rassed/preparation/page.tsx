import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { ConsoleIcon } from "@/components/console-icons";
import { routing } from "@/i18n/routing";
import { canAsk } from "@/lib/assistant";
import { CHECKLIST_ROLES } from "@/lib/preparation";
import { currentUser } from "@/lib/session";
import { PreparationFlow } from "./preparation-flow";

/** The guided tender preparation: questions one at a time, then the procedure, dated steps and documents. */
export default async function Preparation({ params, searchParams }: PageProps<"/[locale]/rassed/preparation">) {
  const { locale: raw } = await params;
  const locale = hasLocale(routing.locales, raw) ? raw : routing.defaultLocale;
  const { q } = await searchParams;
  const first = typeof q === "string" ? q.slice(0, 2000) : "";
  const t = await getTranslations("preparation");
  const user = await currentUser();
  const allowed = user !== null && canAsk(user.roles);

  return (
    <div className="prep">
      <header className="legal-bar">
        <span className="legal-bar-icon" aria-hidden="true">
          <ConsoleIcon name="contract" size={20} />
        </span>
        <div>
          <h2>{t("title")}</h2>
          <p>{t("lede")}</p>
        </div>
      </header>
      {allowed ? (
        <PreparationFlow
          locale={locale === "ar" ? "ar" : "fr"}
          initialQuestion={first}
          canCreate={user.roles.some((r) => (CHECKLIST_ROLES as readonly string[]).includes(r))}
        />
      ) : (
        <section className="panel panel-empty" role="status">
          <p>{t("notAllowed")}</p>
        </section>
      )}
    </div>
  );
}
