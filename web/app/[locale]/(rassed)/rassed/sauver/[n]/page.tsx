import { getLocale, getTranslations } from "next-intl/server";
import { ConsoleIcon } from "@/components/console-icons";
import { Link } from "@/i18n/navigation";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { lotNumber } from "@/lib/dashboard";
import {
  alternativeKey,
  hasAlternatives,
  orderResults,
  parseTender,
  riskPercent,
  riskTone,
  type SaveAction,
  type SaveResult,
} from "@/lib/save";

/**
 * What would save this tender: for each lot, the smallest changes that bring the offer-expiry risk under the
 * threshold, with the new risk and signature date; when nothing in the model does, the alternatives to look
 * into. Proposals computed by proc_or: deciding and organising a session stays with the Director General.
 */
export default async function SaveTender({ params }: PageProps<"/[locale]/rassed/sauver/[n]">) {
  const locale = await getLocale();
  const t = await getTranslations();
  const n = parseTender((await params).n);

  const fail = (title: string, body: string) => (
    <div className="save">
      <Link href="/rassed" className="save-back">
        <ConsoleIcon name="back" size={18} />
        {t("save.back")}
      </Link>
      <section className="panel panel-empty" role="status">
        <h2>{title}</h2>
        <p>{body}</p>
      </section>
    </div>
  );
  if (n === null) return fail(t("save.notFoundTitle"), t("save.notFoundBody"));

  let results: SaveResult[];
  try {
    results = await apiGet<SaveResult[]>(`/tenders/${n}/save`);
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    if (error.status === 404) return fail(t("save.notFoundTitle"), t("save.notFoundBody"));
    if (error.status === 403) return fail(t("save.forbiddenTitle"), t("save.forbiddenBody"));
    return fail(t("dashboard.unavailableTitle"), t("dashboard.unavailableBody"));
  }

  const dateFmt = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { dateStyle: "long", timeZone: "UTC" });
  const day = (iso: string) => dateFmt.format(new Date(`${iso}T00:00:00Z`));
  const lotName = (r: SaveResult) => {
    const lot = lotNumber(r.lot_id);
    return lot === null ? t("dashboard.tender", { n: r.n }) : t("dashboard.tenderLot", { n: r.n, lot });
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
  // The same risk as a thin bar (decorative: the chip beside it carries the value)
  const meter = (risk: number | null) => (
    <span className={`risk-meter risk-${riskTone(risk)}`} aria-hidden="true">
      <span style={{ width: `${Math.round(Math.max(0, Math.min(1, risk ?? 0)) * 100)}%` }} />
    </span>
  );
  const ordered = orderResults(results);
  const threshold = Math.round((results[0]?.threshold ?? 0.5) * 100);

  return (
    <div className="save">
      <Link href="/rassed" className="save-back">
        <ConsoleIcon name="back" size={18} />
        {t("save.back")}
      </Link>
      <header className="save-head">
        <h2>{t("save.title", { n })}</h2>
        <p className="save-lede">{t("save.lede", { threshold })}</p>
        <nav className="save-links" aria-label={t("save.title", { n })}>
          <Link href={`/rassed/ao/${n}`} className="save-file">
            {t("save.openFile")}
          </Link>
          <Link href="/rassed/sauver" className="save-file">
            {t("rescue.link")}
          </Link>
        </nav>
      </header>

      {ordered.map((r) => (
        <section key={r.lot_id} className={`panel save-lot status-${r.status}`} aria-labelledby={`lot-${r.lot_id}`}>
          <div className="save-lot-head">
            <h3 id={`lot-${r.lot_id}`}>{lotName(r)}</h3>
            <span className="save-now">
              {t("save.riskNow")} {chip(r.current_risk, r.current_simulated)}
              {meter(r.current_risk)}
              <span className="risk-basis">{r.current_simulated ? t("save.basisSimulated") : t("save.basisObserved")}</span>
            </span>
          </div>
          <p className="save-verdict">{t(`save.status.${r.status}`, { threshold })}</p>

          {r.options.length > 0 && (
            <ol className={`save-options${r.status === "cannot_save" ? " save-options-attempt" : ""}`}>
              {r.options.map((o, i) => (
                <li key={i} className="save-option">
                  <span className="save-option-name">
                    {r.status === "cannot_save" ? t("save.bestAttempt") : i === 0 ? t("save.firstOption") : t("save.option", { k: i + 1 })}
                  </span>
                  <ul className="save-actions">
                    {o.actions.map((a, j) => (
                      <li key={j}>{lever(a)}</li>
                    ))}
                  </ul>
                  <span className="save-after">
                    <span className="save-after-label">{t("save.riskAfter")}</span>
                    {chip(o.risk, true)}
                    {meter(o.risk)}
                    {o.signature_p50 && <span className="save-date">{t("save.signatureAround", { date: day(o.signature_p50) })}</span>}
                  </span>
                </li>
              ))}
            </ol>
          )}

          {hasAlternatives(r) && (
            <div className="save-alternatives">
              <h4>
                <ConsoleIcon name="idea" size={20} />
                {t("save.alternativesTitle")}
              </h4>
              <ul>
                {r.alternatives.map((text) => {
                  const key = alternativeKey(text);
                  return (
                    <li key={text} lang={key ? undefined : "fr"}>
                      {key ? t(`save.alternative.${key}`) : text}
                    </li>
                  );
                })}
              </ul>
              <p className="save-alt-label">{t("save.alternativesLabel")}</p>
            </div>
          )}
          {r.evaluated_scenarios > 0 && (
            <p className="save-count">{t("save.evaluated", { count: r.evaluated_scenarios })}</p>
          )}
        </section>
      ))}

      <details className="plan-assumptions save-assumptions">
        <summary>{t("save.assumptions")}</summary>
        <ul>
          {(results[0]?.assumptions ?? []).map((a) => (
            <li key={a} lang={locale === "ar" ? "fr" : undefined}>
              {a}
            </li>
          ))}
        </ul>
      </details>
      <p className="save-simulated">{t("save.simulated")}</p>
    </div>
  );
}
