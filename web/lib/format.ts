import type { AppLocale } from "@/i18n/routing";

/** The Intl locale of an app locale. Arabic digits stay as ICU gives them for ar-TN (Western). */
export function intlLocale(locale: AppLocale): string {
  return locale === "ar" ? "ar-TN" : "fr-TN";
}

/** Parses an ISO date or month as UTC midnight, so no process time zone can shift the day. */
function utcDate(iso: string): Date {
  const full = /^\d{4}-\d{2}$/.test(iso) ? `${iso}-01` : iso;
  return new Date(`${full.slice(0, 10)}T00:00:00Z`);
}

/** "2026-03-01" -> "1 mars 2026" (medium date style). */
export function formatDate(iso: string, locale: AppLocale): string {
  return new Intl.DateTimeFormat(intlLocale(locale), { dateStyle: "medium", timeZone: "UTC" }).format(utcDate(iso));
}

/** "2026-03" -> "mars 2026". */
export function formatMonth(iso: string, locale: AppLocale): string {
  return new Intl.DateTimeFormat(intlLocale(locale), { month: "long", year: "numeric", timeZone: "UTC" }).format(
    utcDate(iso),
  );
}

export function formatNumber(value: number, locale: AppLocale): string {
  return new Intl.NumberFormat(intlLocale(locale)).format(value);
}

/** A fraction (0..1) as a percentage, at most one decimal. */
export function formatPercent(fraction: number, locale: AppLocale): string {
  return new Intl.NumberFormat(intlLocale(locale), { style: "percent", maximumFractionDigits: 1 }).format(fraction);
}
