import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { ConsoleIcon } from "@/components/console-icons";
import { MorningCard } from "./morning-card";
import { apiGet } from "@/lib/api";
import { routing } from "@/i18n/routing";
import { canBrief, canPrepareSynthesis, canReadRisk } from "@/lib/briefing";
import { canReadMorning, isMorningView, type MorningView } from "@/lib/morning";
import { currentUser } from "@/lib/session";
import { BriefingForm } from "./briefing-form";

/** The DG briefing: code-written answers to a few questions, and the synthesis draft for a person to validate. */
export default async function Briefing({ params }: { params: Promise<{ locale: string }> }) {
  const { locale: raw } = await params;
  const locale = hasLocale(routing.locales, raw) ? raw : routing.defaultLocale;
  const t = await getTranslations("briefing");
  const tm = await getTranslations("morning");
  const user = await currentUser();
  const readsRisk = user !== null && canReadRisk(user.roles);
  const morning = user !== null && canReadMorning(user.roles) ? await morningView() : undefined;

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
      {morning !== undefined &&
        (morning ? (
          <MorningCard view={morning} audioHref={`/${locale}/rassed/briefing/audio`} locale={locale} />
        ) : (
          <section className="panel panel-empty" role="status">
            <p>{tm("empty")}</p>
          </section>
        ))}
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

/** Today's morning briefing, or null when the platform could not build it (the screen says so). */
async function morningView(): Promise<MorningView | null> {
  try {
    const data = await apiGet<unknown>("/assistant/morning-briefing");
    return isMorningView(data) ? data : null;
  } catch {
    return null;
  }
}
