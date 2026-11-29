import type { AppLocale } from "@/i18n/routing";
import { formatDate, formatMonth, formatNumber } from "@/lib/format";
import { metricText, type AskAnswer, type AskFilters, type MetricInfo } from "@/lib/rassed-ask";

type Translate = (key: string, values?: Record<string, string | number>) => string;

function appliedFilters(filters: AskFilters, locale: AppLocale, t: Translate): { name: string; text: string }[] {
  const place = (g: { fr: string; ar: string }) => (locale === "ar" ? g.ar : g.fr);
  const rows: { name: string; text: string }[] = [];
  if (filters.governorate) rows.push({ name: "governorate", text: place(filters.governorate) });
  if (filters.zone) rows.push({ name: "zone", text: filters.zone.zone });
  if (filters.procedure) rows.push({ name: "procedure", text: filters.procedure });
  if (filters.step) rows.push({ name: "step", text: t(`status.${filters.step}`) });
  if (filters.start || filters.end) {
    const from = filters.start ? formatMonth(`${filters.start}-01`, locale) : "…";
    const to = filters.end ? formatMonth(`${filters.end}-01`, locale) : "…";
    rows.push({ name: "period", text: `${from} – ${to}` });
  }
  return rows.map((row) => ({ name: t(`askData.filterNames.${row.name}`), text: row.text }));
}

function MetricList({ metrics, locale, t }: { metrics: MetricInfo[]; locale: AppLocale; t: Translate }) {
  if (metrics.length === 0) return null;
  return (
    <div data-testid="ask-metrics">
      <h3>{t("askData.available")}</h3>
      <ul>
        {metrics.map((info) => {
          const text = metricText(info, locale);
          return (
            <li key={info.id}>
              <strong>{text.name}</strong> : {text.definition}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/**
 * One answer of the platform. It prints fields of the payload and builds no number: only a status
 * "answered" shows a value, always with the definition, the filters applied and the as-of date.
 */
export function AskDataAnswer({ answer, locale, t }: { answer: AskAnswer; locale: AppLocale; t: Translate }) {
  const asOf = t("askData.asOf", { date: formatDate(answer.as_of, locale) });
  if (answer.status !== "answered" || answer.metric === null) {
    return (
      <div className="ask-answer" data-testid="ask-answer" data-status={answer.status} role="status">
        <p>{t(`askData.status.${answer.status}`)}</p>
        {answer.unknown_terms.length > 0 && (
          <p>
            {t("askData.unknownTerms")} :{" "}
            {answer.unknown_terms.map((term, i) => (
              <span key={i} dir="auto">
                {i > 0 ? ", " : ""}
                {term}
              </span>
            ))}
          </p>
        )}
        {answer.candidates.length > 0 && (
          <div>
            <h3>{t("askData.candidates")}</h3>
            <ul>
              {answer.candidates.map((candidate, i) => (
                <li key={i} dir="auto">
                  {candidate}
                </li>
              ))}
            </ul>
          </div>
        )}
        <MetricList metrics={answer.available_metrics} locale={locale} t={t} />
        {(answer.status === "unknown_place" || answer.status === "not_understood") && answer.governorates.length > 0 && (
          <div data-testid="ask-governorates">
            <h3>{t("askData.governorates")}</h3>
            <ul>
              {answer.governorates.map((g) => (
                <li key={g.code}>{locale === "ar" ? g.ar : g.fr}</li>
              ))}
            </ul>
          </div>
        )}
        <p className="muted">{asOf}</p>
      </div>
    );
  }
  const text = metricText(answer.metric, locale);
  const filters = appliedFilters(answer.filters, locale, t);
  const forecast = answer.forecast;
  return (
    <div className="ask-answer" data-testid="ask-answer" data-status="answered">
      <h3>{text.name}</h3>
      {answer.value !== null && (
        <p data-testid="ask-value">
          <strong dir="ltr">{formatNumber(answer.value, locale)}</strong> {text.unit}
        </p>
      )}
      {forecast !== null && forecast.p10 !== null && forecast.p50 !== null && forecast.p90 !== null && (
        <p data-testid="ask-forecast" dir="ltr">
          {formatDate(forecast.p10, locale)} / {formatDate(forecast.p50, locale)} / {formatDate(forecast.p90, locale)}
        </p>
      )}
      <p>
        <span className="basis-badge sample">{forecast?.simulated ? t("charts.simulated") : t("askData.observed")}</span>
      </p>
      <p>
        <strong>{t("askData.definition")}</strong> : {text.definition}
      </p>
      {filters.length > 0 && (
        <div>
          <h3>{t("askData.filters")}</h3>
          <ul>
            {filters.map((f) => (
              <li key={f.name}>
                {f.name} : {f.text}
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="muted">{asOf}</p>
    </div>
  );
}
