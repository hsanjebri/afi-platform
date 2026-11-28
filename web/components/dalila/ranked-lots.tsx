"use client";

import type { AppLocale } from "@/i18n/routing";
import { formatNumber } from "@/lib/format";
import type { RankedLot } from "@/lib/dalila-conversation";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/** The recorded name of a lot's zone, in the visitor's language, as data. */
export function lotName(lot: RankedLot, locale: AppLocale): string {
  const name = locale === "ar" ? (lot.zone_name_ar ?? lot.zone_name_fr) : (lot.zone_name_fr ?? lot.zone_name_ar);
  return name ?? "";
}

/** The ranked cards, drawn from `ranked` only: nothing is read out of the reply text. */
export function RankedLots({
  ranked,
  candidates,
  t,
  locale,
}: {
  ranked: RankedLot[];
  candidates: number | null;
  t: Translate;
  locale: AppLocale;
}) {
  if (ranked.length === 0) {
    return (
      <p className="panel panel-empty" role="status" data-testid="dalila-no-lot">
        {t("none")}
      </p>
    );
  }
  const count = candidates ?? ranked.length;
  return (
    <section className="ranked" aria-label={t("rankedTitle")}>
      <p className="ranked-count" data-testid="dalila-count">
        {t("candidates", { n: count })}
      </p>
      <ol className="ranked-list">
        {ranked.map((lot) => (
          <li key={lot.lot_id} className="ranked-card" data-lot={lot.lot_id}>
            <p className="ranked-rank">{t("rankLabel", { rank: lot.rank })}</p>
            <p className="ranked-lot">{t("lotLabel", { id: lot.lot_id })}</p>
            <p>{lotName(lot, locale)}</p>
            <p>{lot.area === null ? t("areaUnknown") : t("areaValue", { area: formatNumber(lot.area, locale) })}</p>
            <p>
              {t("scoreValue", {
                score: formatNumber(Number(lot.score), locale),
                max: formatNumber(Number(lot.max_score), locale),
              })}
            </p>
          </li>
        ))}
      </ol>
    </section>
  );
}
