import "./filter-bar.css";

import type { AppLocale } from "@/i18n/routing";
import { dashboardHref } from "@/lib/rassed-dashboard";
import type { AppliedFilters, FilterOption, FilterOptions, PlanGapStepKey } from "@/lib/rassed-dashboard";

type Translate = (key: string, values?: Record<string, number | string>) => string;

type FilterBarProps = {
  filters: AppliedFilters;
  options: FilterOptions;
  step: PlanGapStepKey;
  invalid: string[];
  locale: AppLocale;
  /** A next-intl translator for the `charts` namespace. */
  t: Translate;
};

const SELECTS = [
  { name: "zone", options: "zones" },
  { name: "procedure", options: "procedures" },
  { name: "directorate", options: "directorates" },
] as const;

const INVALID_LABELS: Record<string, string> = {
  start: "start",
  end: "end",
  range: "period",
  zone: "zone",
  procedure: "procedure",
  directorate: "directorate",
  step: "step",
};

/** Procedure codes from the API, shown with the chart legend's labels. */
const PROCEDURES = new Set(["ordinary", "simplified", "framework"]);

function optionLabel(name: string, option: FilterOption, t: Translate): string {
  const text =
    option.value === "unset"
      ? t("filters.unset")
      : name === "procedure" && PROCEDURES.has(option.value)
        ? t(`procedure.${option.value}`)
        : option.value;
  return `${text} (${option.count})`;
}

export function FilterBar({ filters, options, step, invalid, locale, t }: FilterBarProps) {
  const invalidNames = invalid.map((name) => (INVALID_LABELS[name] ? t(`filters.${INVALID_LABELS[name]}`) : name));
  return (
    <form className="filter-bar" method="get" action={`/${locale}/rassed`} data-testid="filter-bar">
      <fieldset>
        <legend>{t("filters.title")}</legend>
        <div className="filter-fields">
          <label>
            <span>
              {t("filters.period")} : {t("filters.start")}
            </span>
            <input type="month" name="start" defaultValue={filters.start ?? ""} />
          </label>
          <label>
            <span>
              {t("filters.period")} : {t("filters.end")}
            </span>
            <input type="month" name="end" defaultValue={filters.end ?? ""} />
          </label>
          {SELECTS.map(({ name, options: optionsKey }) => (
            <label key={name}>
              <span>{t(`filters.${name}`)}</span>
              <select name={name} defaultValue={filters[name] ?? ""}>
                <option value="">{t("filters.all")}</option>
                {options[optionsKey].map((option) => (
                  <option key={option.value} value={option.value}>
                    {optionLabel(name, option, t)}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
        <input type="hidden" name="step" value={step} />
        <div className="filter-actions">
          <button type="submit">{t("filters.apply")}</button>
          <a href={dashboardHref(locale, { step }, {})}>{t("filters.reset")}</a>
        </div>
      </fieldset>
      <p className="filter-count" data-testid="filter-count">
        {t("filters.selected", { selected: filters.lots_selected, total: filters.lots_total })}
      </p>
      {filters.undated_excluded > 0 ? (
        <p className="filter-undated" data-testid="filter-undated">
          {t("filters.undated", { count: filters.undated_excluded })}
        </p>
      ) : null}
      {invalid.length > 0 ? (
        <p className="filter-invalid" role="alert" data-testid="filter-invalid">
          {t("filters.invalid")} : {invalidNames.join(", ")}
        </p>
      ) : null}
    </form>
  );
}
