import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { ConsoleIcon } from "@/components/console-icons";
import { routing } from "@/i18n/routing";
import { canBrief, canPrepareSynthesis, canReadRisk } from "@/lib/briefing";
import { currentUser } from "@/lib/session";
import { BriefingForm } from "./briefing-form";

/** The DG briefing: code-written answers to a few questions, and the synthesis draft for a person to validate. */
export default async function Briefing({ params }: { params: Promise<{ locale: string }> }) {
  const { locale: raw } = await params;
  const locale = hasLocale(routing.locales, raw) ? raw : routing.defaultLocale;
  const t = await getTranslations("briefing");
  const user = await currentUser();
  const readsRisk = user !== null && canReadRisk(user.roles);

  return (
    <div className="brief">
      <header className="brief-hero">
        <span className="brief-hero-icon" aria-hidden="true">
          <ConsoleIcon name="sparkle" size={28} />
        </span>
        <div>
          <h2>{t("title")}</h2>
          <p>{readsRisk ? t("lede") : t("ledeNoRisk")}</p>
        </div>
      </header>
      {user !== null && canBrief(user.roles) ? (
        <>
          <BriefingForm locale={locale} canPrepare={canPrepareSynthesis(user.roles)} canReadRisk={readsRisk} />
          <p className="brief-foot">
            <ConsoleIcon name="ok" size={16} />
            {t("humansDecide")}
          </p>
        </>
      ) : (
        <section className="panel panel-empty" role="status">
          <p>{t("notAllowed")}</p>
        </section>
      )}
    </div>
  );
}
