import { flagMessageKey, ruleBasisKey, type EvaluationFlag, type EvaluationTable } from "@/lib/evaluation";

type Translate = (key: string, values?: Record<string, number | string>) => string;

/** Keys below are relative to the `evaluation` namespace. */
const rel = (key: string) => key.replace(/^evaluation\./, "");

function FlagItem({ flag, t }: { flag: EvaluationFlag; t: Translate }) {
  const basis = ruleBasisKey(flag);
  return (
    <li className="entry-flag">
      <span>{t(rel(flagMessageKey(flag.code)))}</span>
      {basis && (
        <span className="risk-basis">
          {" · "}
          {t(rel(basis), { article: flag.article ?? "", version: flag.version ?? "" })}
        </span>
      )}
    </li>
  );
}

/**
 * One lot's offers side by side, for the committee. Rows keep the order received (the platform orders by receipt,
 * never by amount); no row is singled out and the notice that the decision is the committee's is always shown.
 */
export function EvaluationTableView({ table, t }: { table: EvaluationTable; t: Translate }) {
  const titleId = `evaluation-${table.lot_id}`;
  return (
    <section className="panel tfile-lot" aria-labelledby={titleId}>
      <h3 id={titleId}>
        {t("lotTitle", { lot: table.lot_id })}
        {table.lot_label && <span className="tfile-lot-label"> {table.lot_label}</span>}
        {table.simulated && <span className="entry-flag">{t("simulated")}</span>}
      </h3>
      <p className="tfile-computed" role="note">
        {t("notice")}
      </p>
      <p className="tfile-meta">
        {table.j120 ? t("j120", { date: table.j120 }) : t("j120None")}
        {table.days_to_j120 !== null &&
          ` · ${table.days_to_j120 < 0 ? t("pastBy", { days: -table.days_to_j120 }) : t("daysLeft", { days: table.days_to_j120 })}`}
      </p>

      {table.offers.length === 0 ? (
        <p role="status">{t("empty")}</p>
      ) : (
        <table className="data-table">
          <caption>{t("caption")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("col.position")}</th>
              <th scope="col">{t("col.bidder")}</th>
              <th scope="col">{t("col.receivedOn")}</th>
              <th scope="col">{t("col.amount")}</th>
              <th scope="col">{t("col.deviation")}</th>
              <th scope="col">{t("col.flags")}</th>
            </tr>
          </thead>
          <tbody>
            {table.offers.map((o) => (
              <tr key={`${o.position}-${o.entry_id ?? ""}`} className="evaluation-row">
                <td>{o.position}</td>
                <td>{o.bidder}</td>
                <td>
                  <bdi dir="ltr">{o.received_on}</bdi>
                </td>
                <td>
                  <bdi dir="ltr">{o.amount_excl_vat}</bdi>
                </td>
                <td>{o.deviation_from_others_pct === null ? "—" : <bdi dir="ltr">{`${o.deviation_from_others_pct} %`}</bdi>}</td>
                <td>
                  {o.flags.length === 0 ? (
                    "—"
                  ) : (
                    <ul>
                      {o.flags.map((f) => (
                        <FlagItem key={f.code} flag={f} t={t} />
                      ))}
                    </ul>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {table.statistics && (
        <p className="tfile-computed">
          {t("statistics", {
            count: table.statistics.count,
            minimum: table.statistics.minimum,
            maximum: table.statistics.maximum,
            median: table.statistics.median,
            spread: table.statistics.spread_pct,
          })}
        </p>
      )}

      {table.flags.length > 0 && (
        <ul>
          {table.flags.map((f) => (
            <FlagItem key={f.code} flag={f} t={t} />
          ))}
        </ul>
      )}

      <h4>{t("sessionsTitle")}</h4>
      {table.sessions.length === 0 ? (
        <p>{t("sessionsNone")}</p>
      ) : (
        <ul>
          {table.sessions.map((s) => (
            <li key={`${s.entry_id ?? ""}-${s.held_on}-${s.body}`}>
              {t(`body.${s.body}`)} · <bdi dir="ltr">{s.held_on}</bdi>
              {s.number && ` · ${s.number}`}
              {s.opinion && ` · ${t(`opinion.${s.opinion}`)}`}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
