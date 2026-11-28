"use client";

import { useId, useState, useTransition } from "react";
import { useLocale, useTranslations } from "next-intl";
import { ConsoleIcon } from "@/components/console-icons";
import { lotNumber } from "@/lib/dashboard";
import { EXTRA_PER_WEEK, FASTER_EVALUATION, SESSION_KINDS, percent, type SessionKind } from "@/lib/seances";
import { runWhatIf, type WhatIfOutcome } from "./actions";

interface Props {
  asOf: string;
  horizonDays: number;
  commissionCapacity: number;
  boardCapacity: number;
}

function range(min: number, max: number, step = 1): number[] {
  const out: number[] = [];
  for (let v = min; v <= max; v += step) out.push(v);
  return out;
}

/**
 * Two scenario cards (extra sessions per week, faster evaluation) and one button: the scenario runs on the server
 * (POST /or/what-if); nothing is booked. Choices are radio groups shown as chips.
 */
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

  function reset() {
    setExtra(0);
    setFaster(0);
    setOutcome(null);
    setRan(null);
  }

  const chips = (name: string, values: number[], current: number, set: (v: number) => void, label: (v: number) => string) => (
    <div className="wi-chips" role="radiogroup">
      {values.map((v) => (
        <label key={v} className={`wi-chip${v === current ? " is-on" : ""}`}>
          <input type="radio" name={name} value={v} checked={v === current} onChange={() => set(v)} />
          {label(v)}
        </label>
      ))}
    </div>
  );

  return (
    <section className="panel whatif wi" aria-labelledby={`${baseId}-title`}>
      <header className="wi-head">
        <span className="wi-head-icon" aria-hidden="true">
          <ConsoleIcon name="idea" size={22} />
        </span>
        <div>
          <h2 id={`${baseId}-title`}>{t("heading")}</h2>
          <p className="muted">{t("intro")}</p>
        </div>
      </header>

      <ol className="wi-steps" aria-label={t("how")}>
        {(["step1", "step2", "step3"] as const).map((step, i) => (
          <li key={step}>
            <span className="wi-step-num" aria-hidden="true">
              {i + 1}
            </span>
            <span>{t(step)}</span>
          </li>
        ))}
      </ol>

      <div className="wi-body">
        <fieldset className="wi-card">
          <legend className="wi-card-title">
            <ConsoleIcon name="sessions" size={18} />
            {t("extraLabel")}
          </legend>
          <p className="wi-help">{t("extraHelp")}</p>
          <span className="wi-sub">{t("kindLegend")}</span>
          <div className="wi-segment" role="radiogroup">
            {SESSION_KINDS.map((k) => (
              <label key={k} className={`wi-seg${kind === k ? " is-on" : ""}`}>
                <input type="radio" name={`${baseId}-kind`} value={k} checked={kind === k} onChange={() => setKind(k)} />
                {t(`kind.${k}`)}
              </label>
            ))}
          </div>
          {chips(`${baseId}-extra`, range(EXTRA_PER_WEEK.min, EXTRA_PER_WEEK.max), extra, setExtra, (v) =>
            t("extraValue", { count: v }),
          )}
        </fieldset>

        <fieldset className="wi-card">
          <legend className="wi-card-title">
            <ConsoleIcon name="progress" size={18} />
            {t("fasterLabel")}
          </legend>
          <p className="wi-help">{t("fasterHelp")}</p>
          <span className="wi-sub">{t("fasterValue", { pct: faster })}</span>
          {chips(
            `${baseId}-faster`,
            range(FASTER_EVALUATION.min, FASTER_EVALUATION.max, FASTER_EVALUATION.step),
            faster,
            setFaster,
            (v) => (v === 0 ? t("fasterValue", { pct: 0 }) : `−${v} %`),
          )}
        </fieldset>

        <div className="wi-run">
          <span className="wi-sub">{t("scenarioTitle")}</span>
          <p className="wi-scenario">
            {neutral
              ? t("neutral")
              : t("scenario", {
                  kind: t(`kind.${kind}`),
                  extra: t("extraValue", { count: extra }),
                  faster: t("fasterValue", { pct: faster }),
                })}
          </p>
          <button type="button" className="button wi-go" onClick={simulate} disabled={pending || neutral}>
            <ConsoleIcon name="execution" size={18} />
            {pending ? t("running") : t("run")}
          </button>
          {!neutral && (
            <button type="button" className="wi-reset" onClick={reset}>
              {t("reset")}
            </button>
          )}
        </div>
      </div>

      <div aria-live="polite">
        {outcome && !outcome.ok && (
          <p className="whatif-error" role="status">
            {outcome.status === 403 ? t("forbidden") : t("failed")}
          </p>
        )}
        {outcome?.ok && ran && (
          <div className="wi-result">
            <p className="wi-result-title">
              {t("scenario", {
                kind: t(`kind.${ran.kind}`),
                extra: t("extraValue", { count: ran.extra }),
                faster: t("fasterValue", { pct: ran.faster }),
              })}
            </p>
            <dl className="wi-kpis">
              <div className={outcome.summary.saved.length > 0 ? "is-good" : ""}>
                <dt>{t("savedLots")}</dt>
                <dd>{outcome.summary.saved.length}</dd>
              </div>
              <div>
                <dt>{t("expiredPlan")}</dt>
                <dd>
                  <bdi dir="ltr">
                    {outcome.summary.expiredOld} <span aria-hidden="true">→</span> {outcome.summary.expiredNew}
                  </bdi>
                </dd>
              </div>
              <div className={outcome.summary.expectedNew < outcome.summary.expectedOld ? "is-good" : ""}>
                <dt>{t("expected")}</dt>
                <dd>
                  <bdi dir="ltr">
                    {num.format(outcome.summary.expectedOld)} <span aria-hidden="true">→</span>{" "}
                    {num.format(outcome.summary.expectedNew)}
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
