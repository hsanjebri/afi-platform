"use client";

import { useLocale } from "next-intl";
import { Link, usePathname } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";

export const LOCALE_NAMES: Record<(typeof routing.locales)[number], string> = {
  fr: "Français",
  ar: "العربية",
  en: "English",
  de: "Deutsch",
  tr: "Türkçe",
};

export function LocaleSwitcher({ label }: { label: string }) {
  const pathname = usePathname();
  const current = useLocale();
  return (
    <nav className="locales" aria-label={label}>
      {routing.locales.map((locale) => (
        <Link
          key={locale}
          href={pathname}
          locale={locale}
          lang={locale}
          hrefLang={locale}
          aria-current={locale === current ? "true" : undefined}
        >
          {LOCALE_NAMES[locale]}
        </Link>
      ))}
    </nav>
  );
}
