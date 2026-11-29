import type { Metadata } from "next";
import { hasLocale, NextIntlClientProvider } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { Manrope, Noto_Kufi_Arabic, Noto_Sans_Arabic } from "next/font/google";
import { notFound } from "next/navigation";
import { routing } from "@/i18n/routing";
import { direction } from "@/lib/locale";
import "../globals.css";
import "../console.css";
import "../console-kit.css";
import "../console-screens.css";
import "../console-pages.css";
import "../console-chat.css";
import "../console-extra.css";
import "../console-tools.css";
import "../console-voice.css";
import "../console-records.css";
import "../console-files.css";

// Latin text: Manrope (console refresh, team choice over the brand guide's Arial, which stays the
// fallback). Arabic titles use Monotype Koufi Bold, a paid font; Noto Kufi Arabic stands in for it on
// the web, Noto Sans Arabic for Arabic body text.
const manrope = Manrope({ subsets: ["latin", "latin-ext"], weight: ["400", "500", "600", "700", "800"], variable: "--font-manrope", display: "swap" });
const kufi = Noto_Kufi_Arabic({ subsets: ["arabic"], weight: ["600", "700"], variable: "--font-kufi", display: "swap" });
const naskh = Noto_Sans_Arabic({ subsets: ["arabic"], weight: ["400", "500", "700"], variable: "--font-arabic", display: "swap" });

export function generateStaticParams() {
  return routing.locales.map((locale) => ({ locale }));
}

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("app");
  return { title: { default: t("name"), template: `%s · ${t("name")}` } };
}

export default async function LocaleLayout({ children, params }: LayoutProps<"/[locale]">) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  setRequestLocale(locale);
  return (
    <html lang={locale} dir={direction(locale)} className={`${manrope.variable} ${kufi.variable} ${naskh.variable}`}>
      <body>
        <NextIntlClientProvider>{children}</NextIntlClientProvider>
      </body>
    </html>
  );
}
