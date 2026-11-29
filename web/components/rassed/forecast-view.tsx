import type { AppLocale } from "@/i18n/routing";
import { formatDate } from "@/lib/format";
import { FORECAST_SKIPS, type ForecastRange, type ZoneForecast, type ZoneForecasts } from "@/lib/rassed-forecast";

type Translate = (key: string, values?: Record<string, string | number>) => string;

function NotForecast({ range, t }: { range: ForecastRange; t: Translate }) {
  const reasons = FORECAST_SKIPS.filter((reason) => (range.not_forecast[reason] ?? 0) > 0);
  const total = reasons.reduce((sum, reason) => sum + (range.not_forecast[reason] ?? 0), 0);
  if (total === 0) return <>0</>;
  return (
    <>
      {total}
      <ul className="forecast-reasons">
        {reasons.map((reason) => (
          <li key={reason}>
            {range.not_forecast[reason]} {t(`charts.forecast.reasons.${reason}`)}
          </li>
        ))}
      </ul>
    </>
  );
}

function Row({ zone, locale, t }: { zone: ZoneForecast; locale: AppLocale; t: Translate }) {
  const range = zone.forecast;
  const dates =
    zone.open_lots === 0 ? (
      <td colSpan={3}>{t("charts.forecast.noOpenLots")}</td>
    ) : range.forecast_lots === 0 ? (
      <td colSpan={3}>{t("charts.forecast.noForecast")}</td>
    ) : (
      <>
        {[range.p10, range.p50, range.p90].map((iso, index) => (
          <td key={index} dir="ltr">
            <time dateTime={iso ?? undefined}>{iso === null ? "" : formatDate(iso, locale)}</time>
          </td>
        ))}
      </>
    );
  return (
    <tr data-row={`${zone.governorate ?? ""}|${zone.zone}`}>
      <td>{zone.governorate ?? t("charts.forecast.unlocated")}</td>
      <td>{zone.zone === "" ? t("charts.forecast.unset") : zone.zone}</td>
      <td>{zone.open_lots}</td>
      <td>{range.forecast_lots}</td>
      <td>
        <NotForecast range={range} t={t} />
      </td>
      {dates}
      <td>
        {range.simulated && (
          <>
            <span className="basis-badge sample" data-testid="forecast-simulated">
              {t("charts.simulated")}
            </span>
            {range.thin_steps.length > 0 && (
              <p className="muted">
                {t("charts.forecast.thin", { steps: range.thin_steps.map((step) => t(`status.${step}`)).join(", ") })}
              </p>
            )}
          </>
        )}
      </td>
    </tr>
  );
}

/** The completion forecast by zone, laid out. Sync and given its data, so it can be rendered in tests. */
export function ForecastView({ data, locale, t }: { data: ZoneForecasts | null; locale: AppLocale; t: Translate }) {
  if (data === null)
    return (
      <section className="panel panel-empty" role="status" data-testid="forecast-unavailable">
        <h2>{t("charts.forecast.unavailableTitle")}</h2>
        <p>{t("charts.forecast.unavailableBody")}</p>
      </section>
    );
  if (data.risk_access === "restricted")
    return (
      <section className="panel panel-empty" data-testid="forecast-restricted">
        <p>{t("charts.restricted")}</p>
      </section>
    );
  return (
    <section className="panel" data-testid="forecast" aria-labelledby="forecast-title">
      <h2 id="forecast-title">{t("charts.forecast.title")}</h2>
      <p>{t("charts.forecast.lede")}</p>
      {data.zones.length === 0 ? (
        <p className="muted">{t("charts.forecast.empty")}</p>
      ) : (
        <table className="forecast-table">
          <thead>
            <tr>
              <th scope="col">{t("charts.forecast.governorate")}</th>
              <th scope="col">{t("charts.forecast.zone")}</th>
              <th scope="col">{t("charts.forecast.openLots")}</th>
              <th scope="col">{t("charts.forecast.forecastLots")}</th>
              <th scope="col">{t("charts.forecast.notForecast")}</th>
              <th scope="col">{t("charts.forecast.p10")}</th>
              <th scope="col">{t("charts.forecast.p50")}</th>
              <th scope="col">{t("charts.forecast.p90")}</th>
              <th scope="col">{t("charts.simulated")}</th>
            </tr>
          </thead>
          <tbody>
            {data.zones.map((zone) => (
              <Row key={`${zone.governorate ?? ""}|${zone.zone}`} zone={zone} locale={locale} t={t} />
            ))}
          </tbody>
        </table>
      )}
      {data.n_runs !== null && data.seed !== null && (
        <p className="muted" data-testid="forecast-method">
          {t("charts.forecast.method", { runs: data.n_runs, seed: data.seed })}
        </p>
      )}
    </section>
  );
}
