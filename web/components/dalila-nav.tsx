"use client";

import { useTranslations } from "next-intl";
import { Link, usePathname } from "@/i18n/navigation";
import { ConsoleIcon, type ConsoleIconName } from "./console-icons";

const SCREENS: ReadonlyArray<{ href: string; key: string; icon: ConsoleIconName }> = [
  { href: "/dalila", key: "conversation", icon: "dalila" },
  { href: "/dalila/insights", key: "insights", icon: "dashboard" },
  { href: "/dalila/admin", key: "admin", icon: "admin" },
];

/** The conversation is current on /dalila only; the insights screen owns the paths below it. */
function isCurrent(pathname: string, href: string): boolean {
  return href === "/dalila" ? pathname === href : pathname === href || pathname.startsWith(`${href}/`);
}

/** The screens inside Dalila, listed in the console sidebar. */
export function DalilaNav() {
  const t = useTranslations("dalilaNav");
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
