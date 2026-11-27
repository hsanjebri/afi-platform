import type { AppLocale } from "@/i18n/routing";
import { areaOf, canOpen, homeArea } from "./access";
import { safeNext, splitLocale } from "./paths";
import type { Role } from "./roles";

/**
 * Where to go after sign-in: the requested page when it is safe and the user may open its area,
 * otherwise the user's first area, otherwise the locale root (which explains there is no area).
 */
export function landingPath(locale: AppLocale, roles: readonly Role[], next: unknown): string {
  const wanted = safeNext(typeof next === "string" ? next : null);
  if (wanted) {
    const area = areaOf(splitLocale(wanted).rest);
    if (area && canOpen(area, roles)) return wanted;
  }
  const home = homeArea(roles);
  return home ? `/${locale}/${home}` : `/${locale}`;
}
