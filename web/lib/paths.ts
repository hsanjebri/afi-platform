import { routing, type AppLocale } from "@/i18n/routing";
import { areaOf } from "./access";

/** Splits "/ar/rassed/x" into its locale and the rest ("/rassed/x"); locale is null when absent. */
export function splitLocale(pathname: string): { locale: AppLocale | null; rest: string } {
  const [, first = "", ...more] = pathname.split("/");
  if ((routing.locales as readonly string[]).includes(first)) {
    return { locale: first as AppLocale, rest: "/" + more.join("/") };
  }
  return { locale: null, rest: pathname };
}

/**
 * The page to open after sign-in, taken from the `next` query value only when it is a path inside
 * a console area of this app. Anything else (another site, "//host", "/\host", a scheme, the
 * sign-in page itself, an unknown path) gives null so the caller falls back to the user's home.
 */
export function safeNext(value: string | null | undefined): string | null {
  if (!value || value.length > 512) return null;
  if (!value.startsWith("/") || value.startsWith("//") || value.includes("\\")) return null;
  if (/[\u0000-\u001f\u007f]/.test(value)) return null;
  let url: URL;
  try {
    url = new URL(value, "http://local.invalid");
  } catch {
    return null;
  }
  if (url.origin !== "http://local.invalid") return null;
  const { locale, rest } = splitLocale(url.pathname);
  if (!locale || !areaOf(rest)) return null;
  return url.pathname + url.search;
}
