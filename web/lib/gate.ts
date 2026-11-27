import { routing, type AppLocale } from "@/i18n/routing";
import { areaOf } from "./access";
import { splitLocale } from "./paths";

/**
 * Optimistic check run by proxy.ts before a page renders: a console page without a session cookie
 * goes to the sign-in page, keeping where the user wanted to go. It only looks at the cookie's
 * presence; the console layout validates the session with the API on every render.
 */
export function signInRedirect(pathname: string, search: string, hasSession: boolean): string | null {
  if (hasSession) return null;
  const { locale, rest } = splitLocale(pathname);
  if (!areaOf(rest)) return null;
  const target: AppLocale = locale ?? routing.defaultLocale;
  const wanted = (locale ? pathname : `/${target}${pathname}`) + search;
  return `/${target}/sign-in?next=${encodeURIComponent(wanted)}`;
}
