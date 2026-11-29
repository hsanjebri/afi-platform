import type { ReactNode } from "react";
import { cookies } from "next/headers";
import { getLocale, getTranslations } from "next-intl/server";
import { signOut } from "@/app/[locale]/sign-in/actions";
import { Link, redirect } from "@/i18n/navigation";
import { canOpen, openAreas, type Area } from "@/lib/access";
import { canUseVoice } from "@/lib/voice";
import { AuthUnavailable } from "@/lib/auth";
import { currentUser } from "@/lib/session";
import { AfiLogo } from "./afi-logo";
import { ConsoleIcon } from "./console-icons";
import { LocaleSwitcher } from "./locale-switcher";
import { Notice } from "./notice";
import { SIDEBAR_COOKIE } from "@/lib/sidebar";
import { SidebarToggle } from "./sidebar-toggle";
import { WiredVoiceDock } from "./voice-wired";

const TIME_ZONE = "Africa/Tunis";

/** Two letters for the avatar: first letters of the first two words of the display name. */
function initials(name: string): string {
  const words = name.replace(/\(.*?\)/g, "").trim().split(/\s+/).filter(Boolean);
  return words
    .slice(0, 2)
    .map((word) => word[0]!.toLocaleUpperCase())
    .join("");
}

/**
 * The console layout shared by every area: AFI logo, the area's screens and the other areas in a
 * white sidebar; a greeting, today's date (Tunis time), the language and the user in the top bar.
 */
export async function ConsoleShell({
  area,
  screens,
  children,
}: {
  area: Area;
  /** The area's own screen navigation, shown at the top of the sidebar. */
  screens?: ReactNode;
  children: ReactNode;
}) {
  const locale = await getLocale();
  const t = await getTranslations();
  let user;
  try {
    user = await currentUser();
  } catch (error) {
    if (error instanceof AuthUnavailable)
      return <Notice title={t("shell.unavailableTitle")} body={t("shell.unavailableBody")} />;
    throw error;
  }
  if (!user) return redirect({ href: { pathname: "/sign-in", query: { next: `/${locale}/${area}` } }, locale });

  const allowed = canOpen(area, user.roles);
  const roles = new Intl.ListFormat(locale, { type: "conjunction" }).format(user.roles.map((r) => t(`roles.${r}`)));
  const now = new Date();
  const hour = Number(new Intl.DateTimeFormat("en-GB", { hour: "numeric", hour12: false, timeZone: TIME_ZONE }).format(now));
  // A demo account's name is a French role label (« Direction générale (démo) »): in Arabic it shows as its role.
  // A person's real name is never translated, and the stored identity is left as it is.
  const demo = /\((?:démo|test e2e)\)\s*$/i.test(user.display_name);
  const shownName =
    locale === "ar" && demo && user.roles.length > 0 ? `${t(`roles.${user.roles[0]}`)} (${t("shell.demo")})` : user.display_name;
  const greeting = t(hour >= 18 || hour < 4 ? "shell.greetingEvening" : "shell.greetingMorning");
  const today = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-FR", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: TIME_ZONE,
  }).format(now);
  const otherAreas = openAreas(user.roles).filter((a) => a !== area);
  const collapsed = (await cookies()).get(SIDEBAR_COOKIE)?.value === "collapsed";

  return (
    <div className={`console${collapsed ? " is-collapsed" : ""}`}>
      <aside className="sidebar">
        <Link href={`/${area}`} className="sidebar-brand">
          <AfiLogo alt={t("app.tagline")} />
          <span className="brand-text">
            <span className="brand-word">{t(`areas.${area}`)}</span>
            <span className="brand-tag">{area === "rassed" ? t("shell.brandTagline") : t(`areaHints.${area}`)}</span>
          </span>
        </Link>
        <p className="sidebar-group sidebar-group-first">{t("shell.screens")}</p>
        {screens}
        {otherAreas.length > 0 && (
          <nav className="area-nav" aria-label={t("shell.otherAreas")}>
            <p className="sidebar-group">{t("shell.otherAreas")}</p>
            <ul>
              {otherAreas.map((a) => (
                <li key={a}>
                  <Link href={`/${a}`}>
                    <ConsoleIcon name={a} />
                    <span>{t(`areas.${a}`)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
        )}
        <div className="sidebar-foot">
          <span className="avatar" aria-hidden="true">
            {initials(shownName)}
          </span>
          <span className="user-text">
            <span className="user-name">{shownName}</span>
            <span className="user-roles">{roles}</span>
          </span>
          <form action={signOut} className="sign-out">
            <input type="hidden" name="locale" value={locale} />
            <button type="submit" className="icon-button" title={t("shell.signOut")}>
              <ConsoleIcon name="signOut" size={18} />
              <span className="visually-hidden">{t("shell.signOut")}</span>
            </button>
          </form>
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <SidebarToggle collapsed={collapsed} labels={{ collapse: t("shell.collapse"), expand: t("shell.expand") }} />
          <div className="topbar-heading">
            <h1>
              <span className="greeting">{greeting}</span> <strong>{shownName}</strong>
            </h1>
            <p>{t(`areaHints.${area}`)}</p>
          </div>
          <div className="topbar-tools">
            <span className="date-chip">
              <ConsoleIcon name="calendar" size={16} />
              <span className="visually-hidden">{t("shell.today")} : </span>
              <time dateTime={new Intl.DateTimeFormat("en-CA", { timeZone: TIME_ZONE }).format(now)}>{today}</time>
            </span>
            <LocaleSwitcher label={t("shell.language")} />
          </div>
        </header>
        <main className="content">
          {allowed ? (
            children
          ) : (
            <section className="refused" role="alert">
              <h2>{t("shell.refusedTitle")}</h2>
              <p>{t("shell.refusedBody")}</p>
            </section>
          )}
        </main>
      </div>
      {area === "rassed" && allowed && canUseVoice(user.roles) && <WiredVoiceDock />}
    </div>
  );
}
