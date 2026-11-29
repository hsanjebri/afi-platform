import type { RankRow } from "@/lib/dalila-map-types";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/** The ranked lots in the order the conversation gave them; never re-ranked here. */
export function MapRankedList({ rows, t }: { rows: RankRow[]; t: Translate }) {
  return (
    <section className="dalila-map-ranked" aria-label={t("rankedTitle")}>
      <h3>{t("rankedTitle")}</h3>
      {rows.length === 0 ? (
        <p>{t("rankedEmpty")}</p>
      ) : (
        <ol>
          {rows.map((row) => (
            <li
              key={`${row.rank}-${row.lot_id}`}
              data-rank={row.rank}
              data-lot={row.lot_id}
              data-placed={row.placed ? "true" : "false"}
              data-approximate={row.approximate ? "true" : "false"}
              data-reason={row.reason ?? ""}
            >
              {t("rankedItem", { rank: row.rank, lot: row.lot_id })}
              {row.approximate && <span> ({t("approximate")})</span>}
              {row.reason !== null && <span> ({t(`notOnMap.${row.reason}`)})</span>}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
