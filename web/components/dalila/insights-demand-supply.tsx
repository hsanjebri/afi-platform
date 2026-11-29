import type { AppLocale } from "@/i18n/routing";
import { formatNumber } from "@/lib/format";
import { sortZonesByGap, zoneLabel, type DemandSupply } from "@/lib/dalila-insights";
import { NotShown, type Translate } from "./insights-grid";

/** View 1: released searches per zone against the lots on file, widest gap first. */
export function InsightsDemandSupply({ data, locale, t }: { data: DemandSupply; locale: AppLocale; t: Translate }) {
  const rows = sortZonesByGap(data.rows);
  const n = (value: number) => formatNumber(value, locale);
  return (
    <section className="panel insights-view" data-testid="insights-demand-supply" aria-labelledby="insights-ds-title">
      <h2 id="insights-ds-title">{t("demandSupply.title")}</h2>
      <p className="register-lede">{t("demandSupply.lede")}</p>
      <p className="insights-notice" data-testid="supply-basis-notice" data-basis={data.supply_basis} role="note">
        {t("demandSupply.supplyBasis")}
      </p>
      {rows.length === 0 ? (
        <p className="register-empty">{t("demandSupply.empty")}</p>
      ) : (
        <div className="insights-scroll">
          <table className="insights-table">
            <thead>
              <tr>
                <th scope="col">{t("demandSupply.zone")}</th>
                <th scope="col">{t("demandSupply.demand")}</th>
                <th scope="col">{t("demandSupply.lots")}</th>
                <th scope="col">{t("demandSupply.area")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.zone_code} data-row={row.zone_code}>
                  <th scope="row">{zoneLabel(row, locale, (code) => t("zoneFallback", { code }))}</th>
                  <td>{row.demand_searches === null ? <NotShown t={t} /> : n(row.demand_searches)}</td>
                  <td>{n(row.supply_lots)}</td>
                  <td>
                    {n(row.supply_area_m2)}
                    {row.supply_area_missing > 0 && (
                      <small className="insights-sub">{t("demandSupply.areaMissing", { count: row.supply_area_missing })}</small>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="insights-foot">{t("demandSupply.areaNote")}</p>
    </section>
  );
}
