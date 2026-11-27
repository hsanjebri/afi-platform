import type { AppLocale } from "@/i18n/routing";

/** Writing direction of a locale: Arabic is right-to-left, French left-to-right. */
export function direction(locale: AppLocale): "rtl" | "ltr" {
  return locale === "ar" ? "rtl" : "ltr";
}
