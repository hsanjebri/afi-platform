import type { CSSProperties, ReactNode } from "react";
import { ConsoleIcon } from "@/components/console-icons";
import { getLocale, getTranslations } from "next-intl/server";
import { Link } from "@/i18n/navigation";
import { ApiUnavailable, apiGet, apiPost } from "@/lib/api";
import {
  decimal,
  extendedDue,
  money,
  parseQuery,
  ruler,
  statusTone,
  type ExecutionAnalysis,
  type Exposure,
  type PenaltyLine,
  type SampleContract,
} from "@/lib/execution";
import { canPrepareLetter, canRecordDelivery, paidShare, uncovered, type Delivery } from "@/lib/execution-records";
import { formatDate } from "@/lib/format";
import { PrepareDraft } from "@/components/prepare-draft";
import { canPrepareDraft, formalNoticeEligible } from "@/lib/rassed-tools";
import { currentUser } from "@/lib/session";
import { prepareFormalNotice } from "../prepare-actions";
import { DeliveryForm, PenaltyLetterButton } from "./record-forms";

/** One-click scenarios for the empty state: typed figures only, analysed by the API like any other. */
const EXAMPLES: ReadonlyArray<{ p: string; t: string; f?: string }> = [
  { p: "40", t: "65" },
  { p: "80", t: "75", f: "70" },
  { p: "30", t: "90", f: "60" },
];

/** The three inputs the API may report missing, so the Arabic screen can name them too. */
const MISSING_KEYS: Record<string, string> = {
  "montant du marché": "amount",
  "taux journalier de pénalité": "rate",
  "durée contractuelle": "duration",
};

/**
 * Execution analysis (#159): physical progress versus time consumed, on a sample contract (« simulé ») or on
 * figures a person types. Every figure, the internal status and the recommendations come from proc_execution;
 * the screen decides nothing and sends nothing.
 */
export default async function ExecutionAnalysisScreen({ searchParams }: PageProps<"/[locale]/rassed/execution">) {
  const locale = (await getLocale()) as "fr" | "ar";
  const t = await getTranslations("execution");
  const tp = await getTranslations("prepare");
  const tc = await getTranslations("penaltyCalc");
  const user = await currentUser();
  const mayPrepare = user !== null && canPrepareDraft(user.roles);
  const query = parseQuery(await searchParams);

  let samples: SampleContract[];
  let lines: PenaltyLine[];
  let exposure: Exposure | null = null;
  try {
    lines = await apiGet<PenaltyLine[]>("/execution/penalties");
    lines.sort((a, b) => a.contract.ref.localeCompare(b.contract.ref));
    exposure = await apiGet<Exposure>("/execution/exposure").catch(() => null);
    samples = lines.map((l) => ({ ref: l.contract.ref, subject: l.contract.subject })).sort((a, b) => a.ref.localeCompare(b.ref));
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    const forbidden = error.status === 403;
    return (
      <section className="panel panel-empty" role="status">
        <h2>{forbidden ? t("forbiddenTitle") : t("unavailableTitle")}</h2>
        <p>{forbidden ? t("forbiddenBody") : t("unavailableBody")}</p>
      </section>
    );
  }

  let analysis: ExecutionAnalysis | null = null;
  let problem: "refused" | "notFound" | "unavailable" | null = query.mode === "invalid" ? "refused" : null;
  if (query.mode === "ref") {
    try {
      analysis = await apiGet<ExecutionAnalysis>(`/execution/contracts/${query.ref}/analysis`);
    } catch (error) {
      if (!(error instanceof ApiUnavailable)) throw error;
      problem = error.status === 404 ? "notFound" : error.status === 422 ? "refused" : "unavailable";
    }
  } else if (query.mode === "typed") {
    const r = await apiPost<ExecutionAnalysis>("/execution/analysis", {
      physical_progress: query.progress,
      time_consumed: query.time,
      financial_progress: query.financial,
    });
    if (r.ok) analysis = r.data;
    else problem = r.status === 422 ? "refused" : "unavailable";
  }

  const selected = query.mode === "ref" ? query.ref : null;
  const roles = user?.roles ?? [];
  const selectedLine = selected ? (lines.find((l) => l.contract.ref === selected) ?? null) : null;
  const deliveries = selectedLine
    ? await apiGet<Delivery[]>(`/execution/contracts/${selectedLine.contract.ref}/deliveries`).catch(() => null)
    : null;
  const done = (await searchParams).done === "delivery";
  const typed = query.mode === "typed" ? query : null;
  const pct = (v: string) => `${decimal(v, locale)} %`;
  const day = (iso: string) => formatDate(iso, locale);

  return (
    <div className="exec">
      <header className="exec-head">
        <h2>{t("title")}</h2>
        <p className="exec-lede">{t("lede")}</p>
        <Link href="/rassed/execution/penalite" className="exec-tool-link">
          <ConsoleIcon name="execution" size={16} />
          {tc("link")}
        </Link>
      </header>

      <section className="panel exec-portfolio" aria-labelledby="exec-portfolio-title">
        <div className="exec-portfolio-head">
          <div>
            <h3 id="exec-portfolio-title">
              {t("portfolio.title")} <span className="sample-tag">{t("simulated")}</span>
            </h3>
            <p className="muted">{t("portfolio.lede")}</p>
          </div>
          {exposure && (
            <dl className="exec-kpis">
              <div className="kpi-navy">
                <dt>{t("portfolio.contracts")}</dt>
                <dd>{exposure.contracts}</dd>
              </div>
              <div className="kpi-orange">
                <dt>{t("portfolio.late")}</dt>
                <dd>{exposure.late_contracts}</dd>
              </div>
              <div className="kpi-red">
                <dt>{t("portfolio.exposure")}</dt>
                <dd dir="ltr">{money(exposure.total, locale)}</dd>
              </div>
              <div className="kpi-blue">
                <dt>{t("portfolio.capped")}</dt>
                <dd>{exposure.capped_contracts}</dd>
              </div>
              {exposure.remaining_to_pay !== undefined && (
                <div className="kpi-teal">
                  <dt>{t("records.remainingKpi")}</dt>
                  <dd dir="ltr">{money(exposure.remaining_to_pay, locale)}</dd>
                </div>
              )}
              {exposure.beyond_remaining !== undefined && (
                <div className={uncovered({ beyond_remaining: exposure.beyond_remaining }) ? "kpi-red" : "kpi-green"}>
                  <dt>{t("records.uncoveredKpi")}</dt>
                  <dd dir="ltr">{money(exposure.beyond_remaining, locale)}</dd>
                </div>
              )}
            </dl>
          )}
        </div>
        <div className="exec-table-wrap">
          <table className="exec-table">
            <thead>
              <tr>
                <th scope="col">{t("portfolio.columns.contract")}</th>
                <th scope="col">{t("portfolio.columns.amount")}</th>
                <th scope="col">{t("portfolio.columns.progress")}</th>
                <th scope="col">{t("portfolio.columns.due")}</th>
                <th scope="col">{t("portfolio.columns.state")}</th>
                <th scope="col">{t("portfolio.columns.penalty")}</th>
                <th scope="col">
                  <span className="visually-hidden">{t("portfolio.analyse")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => {
                const progress = l.contract.physical_progress === null ? null : Math.max(0, Math.min(100, Number(l.contract.physical_progress)));
                const isSelected = selected === l.contract.ref;
                return (
                  <tr key={l.contract.ref} className={`state-${l.state}${isSelected ? " is-selected" : ""}`}>
                    <td>
                      <span className="exec-cell-contract">
                        <span className="exec-avatar" aria-hidden="true">
                          <ConsoleIcon name="contract" size={18} />
                        </span>
                        <span>
                          <bdi className="exec-ref">{l.contract.ref}</bdi>
                          <span className="exec-subject" lang="fr">
                            {l.contract.subject}
                          </span>
                        </span>
                      </span>
                    </td>
                    <td dir="ltr" className="num">
                      {money(l.contract.amount_excl_vat, locale)}
                    </td>
                    <td>
                      {progress === null ? (
                        <span className="muted">{t("portfolio.noProgress")}</span>
                      ) : (
                        <span className="exec-progress">
                          <span className="exec-progress-value" dir="ltr">
                            {decimal(String(progress), locale)} %
                          </span>
                          <span className="exec-progress-track" aria-hidden="true">
                            <span style={{ width: `${progress}%` }} />
                          </span>
                        </span>
                      )}
                    </td>
                    <td>
                      {day(extendedDue(l.contract.due, l.contract.suspension_days))}
                      {(l.contract.suspension_days ?? 0) > 0 && (
                        <span className="exec-note"> {t("suspended", { n: l.contract.suspension_days ?? 0 })}</span>
                      )}
                      <span className="exec-late-days">{t("portfolio.daysLate", { n: l.days_late })}</span>
                    </td>
                    <td>
                      <span className={`exec-state state-${l.state}`}>{t(`portfolio.state.${l.state}`)}</span>
                    </td>
                    <td dir="ltr" className="num">
                      {money(l.penalty, locale)}
                      {l.capped && <span className="exec-capped"> {t("capped")}</span>}
                      {l.beyond_remaining !== undefined && uncovered({ beyond_remaining: l.beyond_remaining }) && (
                        <span className="exec-uncovered">{t("records.uncoveredShort", { amount: money(l.beyond_remaining, locale) })}</span>
                      )}
                    </td>
                    <td className="exec-row-action">
                      {isSelected ? (
                        <span className="exec-selected">{t("portfolio.selected")}</span>
                      ) : (
                        <Link href={{ pathname: "/rassed/execution", query: { ref: l.contract.ref } }} className="ack-open">
                          {t("portfolio.analyse")}
                        </Link>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {selectedLine && (
        <Records
          line={selectedLine}
          deliveries={deliveries}
          locale={locale}
          t={t}
          day={day}
          done={done}
          canRecord={canRecordDelivery(roles)}
          canLetter={canPrepareLetter(roles)}
        />
      )}

      <div className="exec-grid">
        <div className="exec-side">
        <section className="panel exec-typed" aria-labelledby="exec-typed-title">
          <div className="exec-typed-head">
            <span className="exec-card-icon" aria-hidden="true">
              <ConsoleIcon name="progress" size={22} />
            </span>
            <div>
              <h3 id="exec-typed-title">{t("typedTitle")}</h3>
              <p className="muted">{t("typedLede")}</p>
            </div>
          </div>
          <form className="exec-form" method="get">
            {(
              [
                { name: "p", label: t("fieldProgress"), hint: t("hintProgress"), value: typed?.progress, required: true },
                { name: "t", label: t("fieldTime"), hint: t("hintTime"), value: typed?.time, required: true },
                { name: "f", label: t("fieldFinancial"), hint: t("hintFinancial"), value: typed?.financial ?? undefined, required: false },
              ] as const
            ).map((field) => (
              <label key={field.name} className="exec-field">
                <span className="exec-field-label">{field.label}</span>
                <span className="exec-field-input">
                  <input
                    name={field.name}
                    inputMode="decimal"
                    required={field.required}
                    pattern="\d{1,3}([.,]\d{1,2})?"
                    defaultValue={field.value ?? ""}
                    placeholder="0"
                    dir="ltr"
                  />
                  <span className="exec-field-suffix" aria-hidden="true">
                    %
                  </span>
                </span>
                <span className="exec-field-hint">{field.hint}</span>
              </label>
            ))}
            <button type="submit" className="button exec-submit">
              <ConsoleIcon name="execution" size={18} />
              {t("analyse")}
            </button>
          </form>
        </section>
        </div>

        <section className="panel exec-result" aria-live="polite">
          {problem && (
            <div role="alert" className="exec-problem">
              <h3>{t(`problem.${problem}Title`)}</h3>
              <p>{t(`problem.${problem}Body`)}</p>
            </div>
          )}
          {!problem && !analysis && (
            <div className="exec-empty">
              <span className="exec-empty-icon" aria-hidden="true">
                <ConsoleIcon name="execution" size={34} />
              </span>
              <h3>{t("emptyTitle")}</h3>
              <p>{t("emptyBody")}</p>
              <p className="exec-examples-title">{t("examplesTitle")}</p>
              <ul className="exec-examples">
                {EXAMPLES.map((e) => (
                  <li key={`${e.p}-${e.t}-${e.f ?? ""}`}>
                    <Link
                      href={{ pathname: "/rassed/execution", query: e.f ? { p: e.p, t: e.t, f: e.f } : { p: e.p, t: e.t } }}
                      className="exec-example"
                    >
                      {e.f ? t("exampleFin", { p: e.p, t: e.t, f: e.f }) : t("example", { p: e.p, t: e.t })}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {analysis && (
            <Result a={analysis} locale={locale} t={t} pct={pct} day={day} samples={samples}>
              {mayPrepare && analysis.contract_ref && formalNoticeEligible(analysis.status) && (
                <PrepareDraft
                  action={prepareFormalNotice}
                  fields={{ ref: analysis.contract_ref }}
                  locale={locale}
                  label={tp("formalNotice")}
                  ariaLabel={tp("formalNoticeFor", { ref: analysis.contract_ref })}
                />
              )}
            </Result>
          )}
        </section>
      </div>
    </div>
  );
}

type T = Awaited<ReturnType<typeof getTranslations<"execution">>>;

function Result({
  a,
  locale,
  t,
  pct,
  day,
  samples,
  children,
}: {
  a: ExecutionAnalysis;
  locale: "fr" | "ar";
  t: T;
  pct: (v: string) => string;
  day: (iso: string) => string;
  samples: SampleContract[];
  /** Actions on this contract (the formal-notice draft), shown under its status. */
  children?: ReactNode;
}) {
  const tone = statusTone(a.status);
  const r = ruler(a);
  const subject = samples.find((s) => s.ref === a.contract_ref)?.subject;
  const missing = a.exposure.missing.map((m) => (MISSING_KEYS[m] ? t(`missing.${MISSING_KEYS[m]}`) : m));
  const at = (v: number): CSSProperties => ({ insetInlineStart: `${v}%` });

  return (
    <>
      <div className="exec-result-head">
        <div>
          <h3>{a.contract_ref ? <bdi>{a.contract_ref}</bdi> : t("typedHeading")}</h3>
          {subject && <p lang="fr">{subject}</p>}
          {a.as_of && <p className="exec-asof">{t("asOf", { date: day(a.as_of) })}</p>}
        </div>
        <div className="exec-badges">
          {a.label && <span className="sample-tag">{t("simulated")}</span>}
          <span className={`exec-status tone-${tone}`}>{t(`status.${a.status}`)}</span>
          {children}
        </div>
      </div>

      <div className="exec-body">
      <div className="exec-main">
      <figure className="ruler" aria-label={t("rulerAria", { progress: pct(a.physical_progress), time: pct(a.time_consumed) })}>
        <div className="ruler-track">
          <div className="ruler-plan" style={{ width: `${r.end}%` }} />
          {r.projected !== null && r.projected > r.end && (
            <div className="ruler-projected" style={{ ...at(r.end), width: `${r.projected - r.end}%` }} />
          )}
          <div className={`ruler-progress tone-${tone}`} style={{ width: `${r.progress}%` }} />
          {r.gap && <div className="ruler-gap" style={{ ...at(r.gap.from), width: `${r.gap.to - r.gap.from}%` }} />}
          <div className="ruler-end" style={at(r.end)}>
            <span>{t("rulerEnd")}</span>
          </div>
          <div className="ruler-time" style={at(r.time)}>
            <span dir="ltr">{pct(a.time_consumed)}</span>
          </div>
        </div>
        <figcaption className="ruler-legend">
          <span className={`key key-progress tone-${tone}`}>{t("legendProgress", { v: pct(a.physical_progress) })}</span>
          <span className="key key-time">{t("legendTime", { v: pct(a.time_consumed) })}</span>
          {a.projected_total_pct && <span className="key key-projected">{t("legendProjected", { v: pct(a.projected_total_pct) })}</span>}
        </figcaption>
      </figure>

      <div className="exec-bars">
        <Bar label={t("fieldProgress")} value={a.physical_progress} tone={tone} pct={pct} />
        <Bar label={t("fieldTime")} value={a.time_consumed} tone="time" pct={pct} />
        {a.financial_progress !== null && <Bar label={t("financial")} value={a.financial_progress} tone="money" pct={pct} />}
      </div>

      <dl className="exec-figures">
        <div>
          <dt>{t("gap")}</dt>
          <dd dir="ltr">{t("points", { v: decimal(a.gap_points, locale) })}</dd>
        </div>
        <div>
          <dt>{t("index")}</dt>
          <dd dir="ltr">{a.progress_index === null ? "—" : decimal(a.progress_index, locale)}</dd>
        </div>
        <div>
          <dt>{t("projectedTotal")}</dt>
          <dd>
            {a.projected_total_pct === null
              ? "—"
              : t("projectedTotalValue", { v: pct(a.projected_total_pct), over: pct(a.projected_overrun_pct ?? "0") })}
          </dd>
        </div>
        <div>
          <dt>{t("projectedDelay")}</dt>
          <dd>{a.projected_delay_days === null ? "—" : t("days", { n: a.projected_delay_days })}</dd>
        </div>
        {a.contractual_end && (
          <div>
            <dt>{t("contractualEnd")}</dt>
            <dd>
              {day(a.contractual_end)}
              {a.suspended_days > 0 && <span className="exec-note"> {t("suspended", { n: a.suspended_days })}</span>}
            </dd>
          </div>
        )}
        {a.projected_end && (
          <div>
            <dt>{t("projectedEnd")}</dt>
            <dd>{day(a.projected_end)}</dd>
          </div>
        )}
        {a.financial_progress !== null && (
          <div>
            <dt>{t("financial")}</dt>
            <dd>
              {pct(a.financial_progress)}
              {a.payment_signal && <span className="exec-note"> {t(`payment.${a.payment_signal}`)}</span>}
            </dd>
          </div>
        )}
      </dl>

      {a.progress_index === null && <p className="exec-note">{t("noIndex")}</p>}
      {Number(a.physical_progress) === 0 && Number(a.time_consumed) > 0 && <p className="exec-note">{t("noExtrapolation")}</p>}

      {a.contractual_late && (
        <p className="exec-late">{a.days_past_end ? t("lateDays", { n: a.days_past_end }) : t("late")}</p>
      )}

      <p className="exec-rule">
        {t(`rule.${a.status}`)} <span className="exec-internal">{t("internal")}</span>
      </p>

      </div>

      <div className="exec-aside">
      <div className="exec-exposure">
        <h4>
          <span className="exec-card-icon" aria-hidden="true">
            <ConsoleIcon name="money" size={20} />
          </span>
          {t("exposureTitle")}
        </h4>
        {a.exposure.penalty !== null ? (
          <>
            <p>
              {t("exposureValue", { days: a.exposure.days ?? 0, amount: money(a.exposure.penalty, locale) })}
              {a.exposure.capped && <strong> {t("capped")}</strong>}
            </p>
            {a.exposure.formula && (
              <p className="exec-formula" dir="ltr" lang="fr">
                {a.exposure.formula}
              </p>
            )}
          </>
        ) : (
          <p>{t("exposureMissing", { missing: missing.join(locale === "ar" ? "، " : ", ") })}</p>
        )}
      </div>

      {a.recommendations.length > 0 && (
        <div className="exec-recos">
          <h4>
            <span className="exec-card-icon" aria-hidden="true">
              <ConsoleIcon name="idea" size={20} />
            </span>
            {t("recommendationsTitle")}
          </h4>
          <ul>
            {a.recommendations.map((rec) => (
              <li key={rec.code}>
                <span className="reco-tag">{t("recommendationTag")}</span> {t(`reco.${rec.code}`)}
              </li>
            ))}
          </ul>
        </div>
      )}

      </div>
      </div>

      <p className="exec-foot">{t("foot")}</p>
    </>
  );
}

/**
 * Payments, delivery and the penalty letter for the selected contract (#57, #58): the amounts come from
 * proc_execution; recording a delivery is confirmed by a person, the letter is a draft to validate.
 */
function Records({
  line,
  deliveries,
  locale,
  t,
  day,
  done,
  canRecord,
  canLetter,
}: {
  line: PenaltyLine;
  deliveries: Delivery[] | null;
  locale: "fr" | "ar";
  t: T;
  day: (iso: string) => string;
  done: boolean;
  canRecord: boolean;
  canLetter: boolean;
}) {
  const c = line.contract;
  const payments = c.payments ?? [];
  const share = line.paid !== undefined ? paidShare(line.paid, c.amount_excl_vat) : null;
  const short = line.beyond_remaining !== undefined && uncovered({ beyond_remaining: line.beyond_remaining });
  const today = new Date().toISOString().slice(0, 10);
  const hasPenalty = Number(line.penalty) > 0;

  return (
    <section id="exec-records" className="panel rec" aria-labelledby="rec-title">
      <header className="rec-head">
        <span className="exec-card-icon" aria-hidden="true">
          <ConsoleIcon name="money" size={22} />
        </span>
        <div>
          <h3 id="rec-title">
            {t("records.title", { ref: c.ref })} <span className="sample-tag">{t("simulated")}</span>
          </h3>
          <p className="muted">{t("records.lede")}</p>
        </div>
      </header>

      {done && (
        <p className="rec-done" role="status">
          <ConsoleIcon name="ok" size={18} /> {t("records.done")}
        </p>
      )}

      <div className="rec-grid">
        <div className="rec-col">
          <h4>{t("records.paymentsTitle")}</h4>
          {line.paid !== undefined && line.remaining_to_pay !== undefined && (
            <>
              <div className="rec-meter" aria-hidden="true">
                <span style={{ inlineSize: `${share ?? 0}%` }} />
              </div>
              <dl className="rec-figures">
                <div>
                  <dt>{t("records.amount")}</dt>
                  <dd dir="ltr">{money(c.amount_excl_vat, locale)}</dd>
                </div>
                <div>
                  <dt>{t("records.paid")}</dt>
                  <dd dir="ltr">{money(line.paid, locale)}</dd>
                </div>
                <div>
                  <dt>{t("records.remaining")}</dt>
                  <dd dir="ltr">{money(line.remaining_to_pay, locale)}</dd>
                </div>
                <div className={short ? "is-short" : undefined}>
                  <dt>{t("records.penalty")}</dt>
                  <dd dir="ltr">{money(line.penalty, locale)}</dd>
                </div>
              </dl>
            </>
          )}
          {short && line.beyond_remaining !== undefined && (
            <p className="rec-warn" role="note">
              <ConsoleIcon name="warning" size={18} />
              {t("records.uncoveredLong", { amount: money(line.beyond_remaining, locale) })}
            </p>
          )}
          {payments.length === 0 ? (
            <p className="muted">{t("records.noPayments")}</p>
          ) : (
            <table className="rec-table">
              <thead>
                <tr>
                  <th scope="col">{t("records.paidOn")}</th>
                  <th scope="col">{t("records.paymentAmount")}</th>
                </tr>
              </thead>
              <tbody>
                {payments.map((p, i) => (
                  <tr key={`${p.paid_on}-${i}`}>
                    <td>{day(p.paid_on)}</td>
                    <td dir="ltr" className="num">
                      {money(p.amount_excl_vat, locale)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="rec-col">
          <h4>{t("records.deliveryTitle")}</h4>
          <dl className="rec-figures rec-figures-two">
            <div>
              <dt>{t("records.due")}</dt>
              <dd>{day(c.due)}</dd>
            </div>
            <div>
              <dt>{t("records.delivered")}</dt>
              <dd>
                {c.delivered ? day(c.delivered) : t("records.notDelivered")}
                {c.delivered && c.delivered_source && (
                  <span className="rec-source">{t(`records.source.${c.delivered_source}`)}</span>
                )}
              </dd>
            </div>
          </dl>
          {canRecord ? (
            <DeliveryForm contractRef={c.ref} locale={locale} today={today} />
          ) : (
            <p className="muted">{t("records.cannotRecord")}</p>
          )}

          {deliveries && deliveries.length > 0 && (
            <details className="rec-history">
              <summary>{t("records.history", { n: deliveries.length })}</summary>
              <ol>
                {deliveries.map((d, i) => (
                  <li key={d.id ?? i}>
                    <strong>{day(d.delivered)}</strong> · {d.recorded_by_name} · {day(d.recorded_at.slice(0, 10))}
                    {d.note && (
                      <span className="rec-note" lang="fr">
                        {" "}
                        « {d.note} »
                      </span>
                    )}
                  </li>
                ))}
              </ol>
            </details>
          )}

          <h4 className="rec-letter-title">{t("records.letterTitle")}</h4>
          {!hasPenalty ? (
            <p className="muted">{t("records.noPenalty")}</p>
          ) : canLetter ? (
            <PenaltyLetterButton contractRef={c.ref} locale={locale} />
          ) : (
            <p className="muted">{t("records.cannotLetter")}</p>
          )}
        </div>
      </div>
    </section>
  );
}

/** One figure as a labelled progress bar (template style); the width is capped at 100 % of the track. */
function Bar({ label, value, tone, pct }: { label: string; value: string; tone: string; pct: (v: string) => string }) {
  const width = Math.max(0, Math.min(100, Number(value)));
  return (
    <div className={`exec-bar bar-${tone}`}>
      <div className="exec-bar-head">
        <span>{label}</span>
        <strong dir="ltr">{pct(value)}</strong>
      </div>
      <div className="exec-bar-track">
        <span style={{ width: `${width}%` }} />
      </div>
    </div>
  );
}
