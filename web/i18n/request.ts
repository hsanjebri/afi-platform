import { hasLocale } from "next-intl";
import { getRequestConfig } from "next-intl/server";
import { locale as rootLocale } from "next/root-params";
import { mergeMessages, type Messages } from "./messages";
import { routing } from "./routing";

async function load(locale: string): Promise<Messages | null> {
  try {
    return (await import(`../messages/${locale}.json`)).default as Messages;
  } catch {
    return null;
  }
}

export default getRequestConfig(async ({ locale }) => {
  const candidate = locale ?? (await rootLocale());
  const resolved = hasLocale(routing.locales, candidate) ? candidate : routing.defaultLocale;
  const fr = (await import("../messages/fr.json")).default as Messages;
  if (resolved === "fr") return { locale: resolved, messages: fr };
  if (resolved === "ar") return { locale: resolved, messages: (await import("../messages/ar.json")).default };
  // Other locales are partial: French fills every key (or the whole file) that is missing.
  return { locale: resolved, messages: mergeMessages(fr, (await load(resolved)) ?? {}) };
});
