import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { Notice } from "@/components/notice";
import { Link } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import { BUSINESS_ROLES, listSignIns, type SignInEvent } from "@/lib/admin";
import { ApiUnavailable } from "@/lib/api";
import { InviteForm, SignInLog } from "./invite-form";

/** Invitations by e-mail, and the sign-in log (who tried, with what outcome; never a typed value). */
export default async function Page({ params }: { params: Promise<{ locale: string }> }) {
  const { locale: raw } = await params;
  const locale = hasLocale(routing.locales, raw) ? raw : routing.defaultLocale;
  const t = await getTranslations({ locale, namespace: "admin" });
  const tPages = await getTranslations({ locale, namespace: "pages" });

  let events: SignInEvent[];
  try {
    events = await listSignIns();
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    const tDashboard = await getTranslations({ locale, namespace: "dashboard" });
    return <Notice title={tDashboard("unavailableTitle")} body={t("unavailable")} />;
  }

  return (
    <div className="admin">
      <section className="panel">
        <h2>{t("inviteTitle")}</h2>
        <InviteForm roles={BUSINESS_ROLES} />
      </section>
      <section className="panel">
        <h2>{t("signInsTitle")}</h2>
        <SignInLog events={events} />
      </section>
      <p>
        <Link href="/admin/modules">{tPages("adminModulesLink")}</Link>
      </p>
    </div>
  );
}
