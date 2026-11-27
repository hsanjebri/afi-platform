import type { ReactNode } from "react";
import { getLocale, getTranslations } from "next-intl/server";
import { signOut } from "@/app/[locale]/sign-in/actions";
import { Link, redirect } from "@/i18n/navigation";
import { canOpen, openAreas, type Area } from "@/lib/access";
import { AuthUnavailable } from "@/lib/auth";
import { currentUser } from "@/lib/session";
import { LocaleSwitcher } from "./locale-switcher";
import { Notice } from "./notice";

/** The console layout shared by every area: area navigation, user, language, sign-out. */
export async function ConsoleShell({ area, children }: { area: Area; children: ReactNode }) {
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
  return (
    <div className="console">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-name">{t("app.name")}</span>
          <span className="brand-tagline">{t("app.tagline")}</span>
        </div>
        <nav aria-label={t("shell.nav")}>
          <ul>
            {openAreas(user.roles).map((a) => (
              <li key={a}>
                <Link href={`/${a}`} aria-current={a === area ? "page" : undefined}>
                  <span className="area-name">{t(`areas.${a}`)}</span>
                  <span className="area-hint">{t(`areaHints.${a}`)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </nav>
        <div className="sidebar-foot">
          <span className="user-name">{user.display_name}</span>
          <span className="user-roles">{roles}</span>
          <form action={signOut}>
            <input type="hidden" name="locale" value={locale} />
            <button type="submit" className="button-link">
              {t("shell.signOut")}
            </button>
          </form>
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <div className="topbar-heading">
            <h1>{t(`areas.${area}`)}</h1>
            <p>{t(`areaHints.${area}`)}</p>
          </div>
          <LocaleSwitcher label={t("shell.language")} />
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
    </div>
  );
}
