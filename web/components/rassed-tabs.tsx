"use client";

import { useTranslations } from "next-intl";
import { Link, usePathname } from "@/i18n/navigation";

const TABS = [
  { href: "/rassed", key: "dashboard" },
  { href: "/rassed/alerts", key: "alerts" },
  { href: "/rassed/seances", key: "sessions" },
  { href: "/rassed/projets", key: "drafts" },
  { href: "/rassed/execution", key: "execution" },
  { href: "/rassed/legal", key: "legal" },
  { href: "/rassed/briefing", key: "briefing" },
] as const;

/** The screens inside Rassed. */
export function RassedTabs() {
  const t = useTranslations("rassedNav");
  const pathname = usePathname();
  return (
    <nav className="area-tabs" aria-label={t("label")}>
      {TABS.map((tab) => (
        <Link key={tab.href} href={tab.href} aria-current={pathname === tab.href ? "page" : undefined}>
          {t(tab.key)}
        </Link>
      ))}
    </nav>
  );
}
