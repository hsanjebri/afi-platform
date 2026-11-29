import type { CSSProperties } from "react";
import { getLocale, getTranslations } from "next-intl/server";
import { ConsoleIcon } from "@/components/console-icons";
import { Link } from "@/i18n/navigation";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { capShare, penaltyQuery, type PenaltyError, type RuleResult } from "@/lib/rassed-tools";

const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v) ?? "";

/**
 * The late-penalty rule on its own (proc_rules, GET /rules/penalty): amount × daily rate × days late, capped
 * at 5 % of the final amount. The platform computes; this page only shows the result and how close it is to
 * the cap. A person validates any deduction.
 */
export default async function PenaltyCalculator({ searchParams }: PageProps<"/[locale]/rassed/execution/penalite">) {
  const locale = (await getLocale()) as "fr" | "ar";
  const t = await getTranslations("penaltyCalc");
  const sp = await searchParams;
  const input = { amount: one(sp.amount), rate: one(sp.rate), days: one(sp.days), final: one(sp.final) };
  const query = penaltyQuery(input);

  let result: RuleResult | null = null;
  let problem: PenaltyError | "rejected" | "unavailable" | null = null;
  if (query && !query.ok) problem = query.error;
  if (query?.ok) {
    try {
      result = await apiGet<RuleResult>(`/rules/penalty?${query.query}`);
    } catch (error) {
      if (!(error instanceof ApiUnavailable)) throw error;
      problem = error.status === 422 ? "rejected" : "unavailable";
    }
  }

  const money = (v: unknown) => {
    const n = Number(v);
    if (!Number.isFinite(n)) return "—";
    return `${new Intl.NumberFormat(locale === "ar" ? "ar-TN" : "fr-TN", { minimumFractionDigits: 3, maximumFractionDigits: 3 }).format(n)} TND`;
  };
  const share = result ? capShare(result.details) : null;
  const capped = result?.details.capped === true;

  const fields = [
    { name: "amount", label: t("amount"), hint: null, value: input.amount, mode: "decimal" as const, required: true },
    { name: "rate", label: t("rate"), hint: t("rateHint"), value: input.rate, mode: "text" as const, required: true },
    { name: "days", label: t("days"), hint: null, value: input.days, mode: "numeric" as const, required: true },
    { name: "final", label: t("final"), hint: t("finalHint"), value: input.final, mode: "decimal" as const, required: false },
  ];

  return (
    <div className="calc">
      <Link href="/rassed/execution" className="save-back">
        {t("back")}
      </Link>
      <header className="calc-head">
        <h2>{t("title")}</h2>
        <p>{t("lede")}</p>
      </header>

      <div className="calc-grid">
        <form className="panel calc-form" method="get">
          {fields.map((f) => (
            <label key={f.name} className={`calc-field${problem === f.name ? " has-error" : ""}`}>
              <span className="calc-label">{f.label}</span>
              <input
                name={f.name}
                defaultValue={f.value}
                inputMode={f.mode}
                required={f.required}
                dir="ltr"
                maxLength={24}
                aria-invalid={problem === f.name || undefined}
                aria-describedby={problem === f.name ? "penalty-error" : undefined}
              />
              {f.hint && <span className="calc-hint">{f.hint}</span>}
            </label>
          ))}
          <button type="submit" className="button calc-submit">
            <ConsoleIcon name="execution" size={18} />
            {t("compute")}
          </button>
        </form>

        <section className="panel calc-result" aria-live="polite">
          {problem && (
            <p id="penalty-error" className="step-error" role="alert">
              {t(`errors.${problem}`)}
            </p>
          )}
          {!problem && !result && <p className="crec-muted">{t("empty")}</p>}
          {result && (
            <>
              <p className="calc-result-label">{t("result")}</p>
              <p className="calc-figure" dir="ltr">
                {money(result.value)}
              </p>
              <p className={`calc-cap ${capped ? "is-capped" : "is-under"}`}>{capped ? t("capped") : t("notCapped")}</p>

              {share !== null && (
                <figure className="calc-gauge" aria-label={t("gauge", { pct: Math.round(share) })}>
                  <div className="calc-gauge-track">
                    <div className={`calc-gauge-fill${capped ? " is-capped" : ""}`} style={{ "--fill": `${share}%` } as CSSProperties} />
                  </div>
                  <figcaption>
                    <span>
                      {t("uncapped")} : <bdi dir="ltr">{money(result.details.uncapped)}</bdi>
                    </span>
                    <span>
                      {t("cap")} : <bdi dir="ltr">{money(result.details.cap)}</bdi>
                    </span>
                  </figcaption>
                </figure>
              )}

              <dl className="calc-facts">
                <div>
                  <dt>{t("formula")}</dt>
                  <dd dir="ltr">{result.formula}</dd>
                </div>
                <div>
                  <dt>{t("source")}</dt>
                  <dd>{result.source}</dd>
                </div>
              </dl>
              <ul className="calc-notes">
                {result.details.applies_without_prior_notice && <li>{t("noticeFree")}</li>}
                {result.flags.includes("final_amount_assumed_equal_to_amount") && <li>{t("finalAssumed")}</li>}
                {result.flags.includes("human_validation_required") && <li className="calc-note-strong">{t("validation")}</li>}
              </ul>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
