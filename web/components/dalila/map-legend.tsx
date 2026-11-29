import type { DrawStatus, LegendEntry, LotRow, StyleClass } from "@/lib/dalila-map-types";

type Translate = (key: string, values?: Record<string, string | number>) => string;

function stateLabel(styleClass: StyleClass, code: number | null, t: Translate): string {
  if (styleClass === "none") return t("stateNone");
  if (styleClass === "other") return t("stateOther");
  return t("stateCode", { code: code ?? "" });
}

/** The legend, the not-drawn count and the table of every lot: statuses are text as well as colour and dash. */
export function MapLegend({
  legend,
  lotRows,
  zonesNotPlaced,
  hasApproximate,
  hasRanked,
  t,
}: {
  legend: LegendEntry[];
  lotRows: LotRow[];
  zonesNotPlaced: number;
  hasApproximate: boolean;
  hasRanked: boolean;
  t: Translate;
}) {
  const notDrawn = lotRows.filter((row) => row.status !== "ok").length;
  return (
    <section className="dalila-map-legend" aria-label={t("legendTitle")}>
      <h3>{t("legendTitle")}</h3>
      <ul>
        <li className="dalila-legend-item">
          <span className="dalila-legend-swatch dalila-legend-swatch-zone" aria-hidden="true" />
          <span>{t("legendZone")}</span>
        </li>
        {hasRanked && (
          <li className="dalila-legend-item">
            <span className="dalila-legend-swatch dalila-legend-swatch-ranked" aria-hidden="true" />
            <span>{t("legendRanked")}</span>
          </li>
        )}
        {hasApproximate && (
          <li className="dalila-legend-item">
            <span className="dalila-legend-swatch dalila-legend-swatch-approximate" aria-hidden="true" />
            <span>{t("legendApproximate")}</span>
          </li>
        )}
        {legend.map((entry) => (
          <li key={`${entry.styleClass}-${entry.code ?? "none"}`} className="dalila-legend-item" data-style={entry.styleClass}>
            <span className="dalila-legend-swatch" data-style={entry.styleClass} aria-hidden="true" />
            <span>{stateLabel(entry.styleClass, entry.code, t)}</span>
            <span className="dalila-legend-count">{t("legendCount", { count: entry.count })}</span>
          </li>
        ))}
      </ul>
      <p className="dalila-legend-note">{t("legendNote")}</p>
      {zonesNotPlaced > 0 && <p className="dalila-legend-zones">{t("zonesNotPlaced", { count: zonesNotPlaced })}</p>}
      {notDrawn > 0 && <p className="dalila-legend-notdrawn">{t("notDrawnTitle", { count: notDrawn })}</p>}
      <details className="dalila-map-data">
        <summary>{t("dataTitle")}</summary>
        <div className="dalila-map-data-scroll">
        <table>
          <caption>{t("dataTitle")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("columns.zone")}</th>
              <th scope="col">{t("columns.lot")}</th>
              <th scope="col">{t("columns.state")}</th>
              <th scope="col">{t("columns.footprint")}</th>
              <th scope="col">{t("columns.rank")}</th>
            </tr>
          </thead>
          <tbody>
            {lotRows.map((row) => (
              <tr key={row.lot_id} data-lot={row.lot_id} data-status={row.status}>
                <td>{row.zone_name ?? t("zoneName", { code: row.zone_code })}</td>
                <th scope="row">{row.lot_number ?? row.lot_id}</th>
                <td>{row.state_code ?? t("stateNone")}</td>
                <td>{t(`footprintStatus.${row.status satisfies DrawStatus}`)}</td>
                <td>{row.rank ?? t("notRanked")}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      </details>
    </section>
  );
}
