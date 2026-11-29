import { getLocale, getTranslations } from "next-intl/server";
import { Link } from "@/i18n/navigation";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { lotNumber } from "@/lib/dashboard";
import { backtestDate, backtestRates, canReadOr, type BacktestResult } from "@/lib/rassed-tools";
import { SAVE_THRESHOLD, orderResults, riskPercent, riskTone, type SaveAction, type SaveResult } from "@/lib/save";
import { currentUser } from "@/lib/session";

async function read<T>(path: string): Promise<{ data: T } | { status: number }> {
  try {
    return { data: await apiGet<T>(path) };
  } catch (error) {
    if (error instanceof ApiUnavailable) return { status: error.status ?? 0 };
    throw error;
  }
}

/**
 * The whole portfolio's rescue plan (GET /or/save): every lot at risk with the smallest set of levers that brings
 * it under the threshold, then the backtest (GET /or/backtest): would the model have warned in time, replayed at
 * a past date. Risks are simulated by the operations-research module; nothing here computes one.
 */
export default async function RescuePlan({ searchParams }: PageProps<"/[locale]/rassed/sauver">) {
  const locale = (await getLocale()) as "fr" | "ar";
  const t = await getTranslations();
  const user = await currentUser();
  const today = new Date().toISOString().slice(0, 10);
  const asOf = backtestDate((await searchParams).as_of, today);

  const dateFmt = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { dateStyle: "medium", timeZone: "UTC" });
  const day = (iso: string | null) => (iso ? dateFmt.format(new Date(`${iso.slice(0, 10)}T00:00:00Z`)) : "—");
  const pct = (v: number) => Math.round(v * 100);

  if (user === null || !canReadOr(user.roles)) {
    return (
      <div className="rescue">
        <section className="panel panel-empty" role="status">
          <p>{t("rescue.forbidden")}</p>
        </section>
      </div>
    );
  }

  const [plan, backtest] = await Promise.all([
    read<SaveResult[]>(`/or/save?threshold=${SAVE_THRESHOLD}`),
    read<BacktestResult>(`/or/backtest?as_of=${asOf}`),
  ]);

  const lotName = (lotId: string, n: number) => {
    const lot = lotNumber(lotId);
    return lot === null ? t("dashboard.tender", { n }) : t("dashboard.tenderLot", { n, lot });
  };
  const lever = (a: SaveAction) =>
    a.lever === "sign_within"
      ? t("save.lever.sign_within", { days: a.days ?? 0 })
      : a.on
        ? t(`save.lever.${a.lever}`, { date: day(a.on) })
        : a.description;
  const chip = (risk: number | null, simulated: boolean) => (
    <span className={`risk-chip risk-${riskTone(risk)}`} aria-label={t("save.riskAria", { pct: riskPercent(risk, simulated) })}>
      <bdi dir="ltr">{riskPercent(risk, simulated)}</bdi>
    </span>
  );

  // a rescue plan leads with what can still be saved, then what has no lever, then what has already expired
  const rank: Partial<Record<SaveResult["status"], number>> = { saved: 0, cannot_save: 1, expired: 2 };
  const rows =
    "data" in plan
      ? orderResults(plan.data)
          .filter((r) => r.status in rank)
          .sort((a, b) => (rank[a.status] ?? 9) - (rank[b.status] ?? 9))
      : [];
  const count = (s: SaveResult["status"]) => ("data" in plan ? plan.data.filter((r) => r.status === s).length : 0);

  return (
    <div className="rescue">
      <header className="calc-head">
        <h2>{t("rescue.title")}</h2>
        <p>{t("rescue.lede")}</p>
        <p className="crec-muted">{t("rescue.threshold", { pct: pct(SAVE_THRESHOLD) })}</p>
      </header>

      <section className="panel" aria-labelledby="rescue-plan-title">
        <h3 id="rescue-plan-title" className="visually-hidden">
          {t("rescue.title")}
        </h3>
        {"status" in plan ? (
          <p role="alert">{plan.status === 403 ? t("rescue.forbidden") : t("rescue.unavailable")}</p>
        ) : (
          <>
            <dl className="rescue-kpis">
              <div>
                <dt>{t("rescue.kpiLots")}</dt>
                <dd>{rows.length}</dd>
              </div>
              <div className="is-saved">
                <dt>{t("rescue.kpiSaved")}</dt>
                <dd>{count("saved")}</dd>
              </div>
              <div className="is-cannot">
                <dt>{t("rescue.kpiCannot")}</dt>
                <dd>{count("cannot_save")}</dd>
              </div>
              <div className="is-expired">
                <dt>{t("rescue.kpiExpired")}</dt>
                <dd>{count("expired")}</dd>
              </div>
            </dl>
            {rows.length === 0 ? (
              <p className="crec-muted">{t("rescue.empty")}</p>
            ) : (
              <div className="exec-table-wrap">
                <table className="exec-table rescue-table">
                  <thead>
                    <tr>
                      <th scope="col">{t("rescue.lot")}</th>
                      <th scope="col">{t("rescue.status")}</th>
                      <th scope="col">{t("rescue.now")}</th>
                      <th scope="col">{t("rescue.best")}</th>
                      <th scope="col">{t("rescue.actions")}</th>
                      <th scope="col">
                        <span className="visually-hidden">{t("rescue.open")}</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => {
                      const best = r.options[0];
                      return (
                        <tr key={r.lot_id} className={`rescue-${r.status}`}>
                          <th scope="row">{lotName(r.lot_id, r.n)}</th>
                          <td>
                            <span className={`rescue-status status-${r.status}`}>{t(`rescue.statusName.${r.status}`)}</span>
                          </td>
                          <td>{chip(r.current_risk, r.current_simulated)}</td>
                          <td>{best ? chip(best.risk, true) : <span className="crec-muted">{t("rescue.noOption")}</span>}</td>
                          <td>
                            {best ? (
                              <ul className="rescue-levers">
                                {best.actions.map((a, i) => (
                                  <li key={i}>{lever(a)}</li>
                                ))}
                              </ul>
                            ) : (
                              "—"
                            )}
                          </td>
                          <td className="exec-row-action">
                            <Link href={`/rassed/sauver/${r.n}`} className="ack-open">
                              {t("rescue.open")}
                            </Link>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </section>

      <section className="panel rescue-backtest" aria-labelledby="backtest-title">
        <div className="rescue-backtest-head">
          <div>
            <h3 id="backtest-title">{t("rescue.backtestTitle")}</h3>
            <p className="crec-muted">{t("rescue.backtestLede")}</p>
          </div>
          <form method="get" className="rescue-asof">
            <label>
              {t("rescue.asOf")}
              <input type="date" name="as_of" defaultValue={asOf} max={today} required />
            </label>
            <button type="submit" className="ack-open">
              {t("rescue.run")}
            </button>
          </form>
        </div>

        {"status" in backtest ? (
          <p role="alert">{t("rescue.backtestUnavailable")}</p>
        ) : (
          (() => {
            const b = backtest.data;
            const c = b.confusion;
            const rates = backtestRates(c);
            return (
              <>
                <p className="crec-muted">
                  {t("rescue.truth", { date: day(b.truth_date) })} · {t("rescue.runs", { n: b.run.n_runs, seed: b.run.seed })}
                </p>
                {b.rows.length === 0 ? (
                  <p className="crec-muted">{t("rescue.backtestEmpty")}</p>
                ) : (
                  <>
                    <div className="rescue-confusion" role="table" aria-label={t("rescue.backtestTitle")}>
                      <div className="cell is-good" role="row">
                        <strong role="cell">{c.warned_expired ?? 0}</strong>
                        <span role="cell">{t("rescue.warnedExpired")}</span>
                      </div>
                      <div className="cell is-bad" role="row">
                        <strong role="cell">{c.warned_on_time ?? 0}</strong>
                        <span role="cell">{t("rescue.warnedOnTime")}</span>
                      </div>
                      <div className="cell is-bad" role="row">
                        <strong role="cell">{c.missed_expired ?? 0}</strong>
                        <span role="cell">{t("rescue.missedExpired")}</span>
                      </div>
                      <div className="cell is-good" role="row">
                        <strong role="cell">{c.quiet_on_time ?? 0}</strong>
                        <span role="cell">{t("rescue.quietOnTime")}</span>
                      </div>
                    </div>
                    <ul className="rescue-rates">
                      {rates.precision !== null && <li>{t("rescue.precision", { pct: pct(rates.precision) })}</li>}
                      {rates.recall !== null && <li>{t("rescue.recall", { pct: pct(rates.recall) })}</li>}
                      {b.brier_score !== null && <li>{t("rescue.brier", { v: b.brier_score.toFixed(3) })}</li>}
                    </ul>
                    <details className="tfile-log">
                      <summary>{t("rescue.rowsTitle", { count: b.rows.length })}</summary>
                      <div className="exec-table-wrap">
                        <table className="exec-table">
                          <thead>
                            <tr>
                              <th scope="col">{t("rescue.lot")}</th>
                              <th scope="col">{t("rescue.predicted")}</th>
                              <th scope="col">{t("rescue.outcome")}</th>
                            </tr>
                          </thead>
                          <tbody>
                            {b.rows.map((row) => (
                              <tr key={row.lot_id}>
                                <th scope="row">{lotName(row.lot_id, row.n)}</th>
                                <td>{chip(row.predicted_risk, row.predicted_simulated)}</td>
                                <td>{t.has(`rescue.outcomeName.${row.outcome}`) ? t(`rescue.outcomeName.${row.outcome}`) : row.outcome}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </details>
                  </>
                )}
              </>
            );
          })()
        )}
      </section>
    </div>
  );
}
