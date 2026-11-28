"use client";

import { useId, useState, useTransition } from "react";
import { useLocale, useTranslations } from "next-intl";
import { lotNumber } from "@/lib/dashboard";
import { EXTRA_PER_WEEK, FASTER_EVALUATION, SESSION_KINDS, percent, type SessionKind } from "@/lib/seances";
import { runWhatIf, type WhatIfOutcome } from "./actions";

interface Props {
  asOf: string;
  horizonDays: number;
  commissionCapacity: number;
  boardCapacity: number;
}

/** Two sliders and one button: the scenario runs on the server (POST /or/what-if); nothing is booked. */
export function WhatIfPanel({ asOf, horizonDays, commissionCapacity, boardCapacity }: Props) {
  const t = useTranslations("seances.whatIf");
  const tLot = useTranslations("dashboard");
  const locale = useLocale();
  const [extra, setExtra] = useState(0);
  const [kind, setKind] = useState<SessionKind>("board");
  const [faster, setFaster] = useState(0);
  const [outcome, setOutcome] = useState<WhatIfOutcome | null>(null);
  const [ran, setRan] = useState<{ extra: number; kind: SessionKind; faster: number } | null>(null);
  const [pending, start] = useTransition();
  const baseId = useId();
  const extraId = `${baseId}-extra`;
  const fasterId = `${baseId}-faster`;
  const num = new Intl.NumberFormat(locale === "ar" ? "ar-TN" : "fr-TN", { maximumFractionDigits: 1 });
  const lotName = (id: string) => {
    const n = Number(id.split(".")[0]);
    const lot = lotNumber(id);
    return lot === null ? tLot("tender", { n }) : tLot("tenderLot", { n, lot });
  };
  const neutral = extra === 0 && faster === 0;

  function simulate() {
    start(async () => {
      const r = await runWhatIf({
        extraPerWeek: extra,
        extraKind: kind,
        fasterPct: faster,
        asOf,
        horizonDays,
        commissionCapacity,
        boardCapacity,
      });
      setOutcome(r);
      setRan({ extra, kind, faster });
    });
  }

  return (
    <section className="panel whatif" aria-labelledby={`${baseId}-title`}>
      <h2 id={`${baseId}-title`}>{t("title")}</h2>
      <p className="muted whatif-intro">{t("intro")}</p>
      <div className="whatif-controls">
        <div className="whatif-control">
          <label htmlFor={extraId} className="whatif-name">
            {t("extraLabel")}
          </label>
          <fieldset className="whatif-kind">
            <legend className="plan-sr">{t("kindLegend")}</legend>
            {SESSION_KINDS.map((k) => (
              <label key={k}>
                <input type="radio" name={`${baseId}-kind`} value={k} checked={kind === k} onChange={() => setKind(k)} />
                {t(`kind.${k}`)}
              </label>
            ))}
          </fieldset>
          <input
            id={extraId}
            type="range"
            min={EXTRA_PER_WEEK.min}
            max={EXTRA_PER_WEEK.max}
            step={1}
            value={extra}
            onChange={(e) => setExtra(Number(e.target.value))}
            aria-valuetext={t("extraValue", { count: extra })}
          />
          <output htmlFor={extraId} className="whatif-value">
            {t("extraValue", { count: extra })}
          </output>
        </div>
        <div className="whatif-control">
          <label htmlFor={fasterId} className="whatif-name">
            {t("fasterLabel")}
          </label>
          <input
            id={fasterId}
            type="range"
            min={FASTER_EVALUATION.min}
            max={FASTER_EVALUATION.max}
            step={FASTER_EVALUATION.step}
            value={faster}
            onChange={(e) => setFaster(Number(e.target.value))}
            aria-valuetext={t("fasterValue", { pct: faster })}
          />
          <output htmlFor={fasterId} className="whatif-value">
            {t("fasterValue", { pct: faster })}
          </output>
        </div>
        <button type="button" className="button" onClick={simulate} disabled={pending || neutral}>
          {pending ? t("running") : t("run")}
        </button>
      </div>
      {neutral && !outcome && <p className="muted whatif-hint">{t("neutral")}</p>}

      <div aria-live="polite">
        {outcome && !outcome.ok && (
          <p className="whatif-error" role="status">
            {outcome.status === 403 ? t("forbidden") : t("failed")}
          </p>
        )}
        {outcome?.ok && ran && (
          <div className="whatif-result">
            <p className="whatif-scenario">
              {t("scenario", {
                kind: t(`kind.${ran.kind}`),
                extra: t("extraValue", { count: ran.extra }),
                faster: t("fasterValue", { pct: ran.faster }),
              })}
            </p>
            <dl className="whatif-figures">
              <div>
                <dt>{t("savedLots")}</dt>
                <dd className={outcome.summary.saved.length > 0 ? "whatif-good" : undefined}>{outcome.summary.saved.length}</dd>
              </div>
              <div>
                <dt>{t("expiredPlan")}</dt>
                <dd>
                  <bdi dir="ltr">
                    {outcome.summary.expiredOld} → {outcome.summary.expiredNew}
                  </bdi>
                </dd>
              </div>
              <div>
                <dt>{t("expected")}</dt>
                <dd>
                  <bdi dir="ltr">
                    {num.format(outcome.summary.expectedOld)} → {num.format(outcome.summary.expectedNew)}
                  </bdi>
                </dd>
              </div>
            </dl>
            {outcome.summary.saved.length > 0 && (
              <p className="whatif-saved-list">
                {t("savedList", { lots: outcome.summary.saved.map(lotName).join(locale === "ar" ? "، " : ", ") })}
              </p>
            )}
            {outcome.summary.moved.length > 0 ? (
              <table className="whatif-table">
                <caption>{t("movedCaption")}</caption>
                <thead>
                  <tr>
                    <th scope="col">{t("lot")}</th>
                    <th scope="col">{t("riskNow")}</th>
                    <th scope="col">{t("riskThen")}</th>
                  </tr>
                </thead>
                <tbody>
                  {outcome.summary.moved.map((d) => (
                    <tr key={d.lot_id}>
                      <th scope="row">{lotName(d.lot_id)}</th>
                      <td>
                        <bdi dir="ltr">{percent(d.old_risk, d.old_simulated)}</bdi>
                      </td>
                      <td className={d.new_risk < d.old_risk ? "whatif-good" : "whatif-bad"}>
                        <bdi dir="ltr">{percent(d.new_risk, d.new_simulated)}</bdi>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="muted">{t("noChange")}</p>
            )}
            <p className="plan-simulated">{t("simulated")}</p>
          </div>
        )}
      </div>
    </section>
  );
}
