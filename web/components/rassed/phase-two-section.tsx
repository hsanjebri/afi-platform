import { getLocale, getTranslations } from "next-intl/server";

import type { AppLocale } from "@/i18n/routing";
import { ApiUnavailable, apiGet } from "@/lib/api";
import type { RawParams } from "@/lib/rassed-dashboard";
import { parseLoadPlan, parsePhaseTwo, type PhaseTwoCharts } from "@/lib/rassed-phase-two";

import { PhaseTwoView } from "./phase-two-view";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/**
 * Fetched on its own, inside a Suspense boundary, so the committee solver never delays the rest of the
 * dashboard; an unreachable or unreadable answer replaces only this section.
 */
export async function PhaseTwoSection({ query, raw }: { query: URLSearchParams; raw: RawParams }) {
  const locale = (await getLocale()) as AppLocale;
  const t = (await getTranslations()) as unknown as Translate;
  let data: PhaseTwoCharts | null = null;
  try {
    data = parsePhaseTwo(await apiGet<unknown>(`/dashboard/rassed/phase-two?${query.toString()}`));
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
  }
  const plan = parseLoadPlan(raw instanceof URLSearchParams ? (raw.get("load_plan") ?? undefined) : raw.load_plan);
  return <PhaseTwoView data={data} plan={plan} current={raw} locale={locale} t={t} />;
}
