import { createTranslator } from "next-intl";

import type { AppLocale } from "@/i18n/routing";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const messages = { fr, ar } as const;

export type Translate = (key: string, values?: Record<string, string | number>) => string;

export function translatorFor(locale: AppLocale): Translate {
  return createTranslator({ locale, messages: messages[locale] as never }) as unknown as Translate;
}

/** Points of a named polyline in an SVG string. */
export function pointsOf(html: string, name: string): [number, number][] {
  const tag = new RegExp(`<polyline[^>]*data-series="${name}"[^>]*>`).exec(html)![0];
  return /points="([^"]*)"/
    .exec(tag)![1]
    .split(" ")
    .map((p) => p.split(",").map(Number) as [number, number]);
}
