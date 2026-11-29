import "./phase-two.css";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/** The provenance of a chart: what its numbers rest on, and whether the dashboard filters reach it. */
export function ChartBadges({
  badge,
  tone,
  filtersApply,
  t,
}: {
  badge: string;
  tone: "sample" | "tracking";
  filtersApply: boolean;
  t: Translate;
}) {
  return (
    <ul className="chart-badges">
      <li>
        <span className={`basis-badge ${tone}`}>{badge}</span>
      </li>
      {filtersApply ? null : (
        <li>
          <span className="basis-note">{t("charts.phaseTwo.filtersNotApplied")}</span>
        </li>
      )}
    </ul>
  );
}
