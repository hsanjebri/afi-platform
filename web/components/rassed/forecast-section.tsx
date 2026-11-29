import { getLocale, getTranslations } from "next-intl/server";

import type { AppLocale } from "@/i18n/routing";
import { ApiUnavailable, apiGet } from "@/lib/api";
import type { RawParams } from "@/lib/rassed-dashboard";
import { parseForecast, type ZoneForecasts } from "@/lib/rassed-forecast";

import { ForecastView } from "./forecast-view";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/**
 * Fetched on its own, inside a Suspense boundary, so the Monte Carlo run never delays the rest of the
 * dashboard; an unreachable or unreadable answer replaces only this section.
 */
export async function ForecastSection({ query }: { query: URLSearchParams; raw: RawParams }) {
  const locale = (await getLocale()) as AppLocale;
  const t = (await getTranslations()) as unknown as Translate;
  let data: ZoneForecasts | null = null;
  try {
    data = parseForecast(await apiGet<unknown>(`/dashboard/rassed/forecast?${query.toString()}`));
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
  }
  return <ForecastView data={data} locale={locale} t={t} />;
}
