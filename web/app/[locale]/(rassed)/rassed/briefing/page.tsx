import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { routing } from "@/i18n/routing";
import { canBrief, canPrepareSynthesis } from "@/lib/briefing";
import { currentUser } from "@/lib/session";
import { BriefingForm } from "./briefing-form";

/** The DG briefing: code-written answers to a few questions, and the synthesis draft for a person to validate. */
export default async function Briefing({ params }: { params: Promise<{ locale: string }> }) {
  const { locale: raw } = await params;
  const locale = hasLocale(routing.locales, raw) ? raw : routing.defaultLocale;
  const t = await getTranslations("briefing");
  const user = await currentUser();

  return (
    <div className="register">
      <section className="register-head">
        <h2>{t("title")}</h2>
        <p className="register-lede">{t("lede")}</p>
      </section>
      {user !== null && canBrief(user.roles) ? (
        <>
          <BriefingForm locale={locale} canPrepare={canPrepareSynthesis(user.roles)} />
          <p className="dashboard-foot">{t("humansDecide")}</p>
        </>
      ) : (
        <section className="panel panel-empty" role="status">
          <p>{t("notAllowed")}</p>
        </section>
      )}
    </div>
  );
}
