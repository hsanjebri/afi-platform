import { describe, expect, it } from "vitest";
import { intlLocale } from "@/lib/format";
import { routing } from "@/i18n/routing";

describe("intlLocale", () => {
  it.each([
    ["ar", "ar-TN"],
    ["fr", "fr-TN"],
    ["en", "en-TN"],
    ["de", "de-TN"],
    ["tr", "tr-TN"],
  ] as const)("maps %s to %s", (locale, expected) => expect(intlLocale(locale)).toBe(expected));

  it("covers every routed locale", () => {
    expect(routing.locales).toHaveLength(5);
    for (const locale of routing.locales) expect(intlLocale(locale)).toBe(`${locale}-TN`);
  });
});

describe("locale switcher", () => {
  it("names every routed locale", async () => {
    const { LOCALE_NAMES } = await import("@/components/locale-switcher");
    for (const locale of routing.locales) expect(LOCALE_NAMES[locale].trim()).not.toBe("");
  });
});
