"use client";

import { useTranslations } from "next-intl";
import { Link, usePathname } from "@/i18n/navigation";
import { ConsoleIcon, type ConsoleIconName } from "./console-icons";

const SCREENS: ReadonlyArray<{ href: string; key: string; icon: ConsoleIconName }> = [
  { href: "/rassed", key: "dashboard", icon: "dashboard" },
  { href: "/rassed/alerts", key: "alerts", icon: "alerts" },
  { href: "/rassed/seances", key: "sessions", icon: "sessions" },
  { href: "/rassed/preparation", key: "preparation", icon: "prepare" },
  { href: "/rassed/projets", key: "drafts", icon: "contract" },
  { href: "/rassed/plan", key: "plan", icon: "plan" },
  { href: "/rassed/execution", key: "execution", icon: "execution" },
  { href: "/rassed/legal", key: "legal", icon: "legal" },
  { href: "/rassed/rules", key: "rules", icon: "legal" },
  { href: "/rassed/veille", key: "watch", icon: "watch" },
  { href: "/rassed/briefing", key: "briefing", icon: "sparkle" },
];

/** A screen is current on its own path and on the pages below it (/rassed/sauver/5 stays on the dashboard). */
function isCurrent(pathname: string, href: string): boolean {
  if (href === "/rassed") return pathname === "/rassed" || pathname.startsWith("/rassed/sauver");
  return pathname === href || pathname.startsWith(`${href}/`);
}

/** The screens inside Rassed, listed in the console sidebar. */
export function RassedNav() {
  const t = useTranslations("rassedNav");
  const pathname = usePathname();
  return (
    <nav className="screen-nav" aria-label={t("label")}>
      <ul>
        {SCREENS.map((screen) => (
          <li key={screen.href}>
            <Link href={screen.href} title={t(screen.key)} aria-current={isCurrent(pathname, screen.href) ? "page" : undefined}>
              <ConsoleIcon name={screen.icon} />
              <span>{t(screen.key)}</span>
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
