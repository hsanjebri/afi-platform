"use client";

import type { AppLocale } from "@/i18n/routing";
import { formatNumber } from "@/lib/format";
import type { Outcome, RankedLot } from "@/lib/dalila-conversation";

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
  outcome,
  t,
  locale,
}: {
  ranked: RankedLot[];
  candidates: number | null;
  outcome: Outcome;
  t: Translate;
  locale: AppLocale;
}) {
  if (ranked.length === 0) {
    // the "no lot" message belongs to a finished search, not to the questions before it
    if (outcome !== "none_found") return null;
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
        {count > ranked.length
          ? t("candidatesTop", { n: count, shown: ranked.length })
          : t("candidates", { n: count })}
      </p>
      <ol className="ranked-list">
        {ranked.map((lot) => (
          <li key={lot.lot_id} className="ranked-card" data-lot={lot.lot_id}>
            <div className="ranked-card-head" data-testid="dalila-card-head">
              <span className="brief-lot ranked-rank">{t("rankLabel", { rank: lot.rank })}</span>
              <h4 className="ranked-lot">{t("lotLabel", { id: lot.lot_id })}</h4>
            </div>
            <p className="ranked-meta">{lotName(lot, locale)}</p>
            <p className="ranked-meta">
              {lot.area === null ? t("areaUnknown") : t("areaValue", { area: formatNumber(lot.area, locale) })}
            </p>
            <p className="ranked-meta">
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
