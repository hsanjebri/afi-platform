import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ForecastView } from "@/components/rassed/forecast-view";
import type { AppLocale } from "@/i18n/routing";
import { formatDate } from "@/lib/format";
import type { ForecastRange, ZoneForecast, ZoneForecasts } from "@/lib/rassed-forecast";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

import { translatorFor } from "./phase-two-render";

const range = (over: Partial<ForecastRange> = {}): ForecastRange => ({
  lots: 3,
  forecast_lots: 2,
  not_forecast: { missing_dates: 1 },
  p10: "2027-01-10",
  p50: "2027-02-01",
  p90: "2027-03-15",
  simulated: false,
  label: null,
  thin_steps: [],
  ...over,
});
const zone = (over: Partial<ZoneForecast> = {}): ZoneForecast => ({
  governorate: "Sfax",
  zone: "Zone A",
  lots: 3,
  open_lots: 3,
  forecast: range(),
  ...over,
});
const data = (zones: ZoneForecast[], over: Partial<ZoneForecasts> = {}): ZoneForecasts => ({
  as_of: "2026-11-29",
  risk_access: "full",
  zones,
  applied: { start: null, end: null, zone: null, procedure: null, directorate: null, lots_total: 3, lots_selected: 3, undated_excluded: 0 },
  n_runs: 1000,
  seed: 42,
  thin_threshold: 5,
  ...over,
});
const render = (locale: AppLocale, d: ZoneForecasts | null) =>
  renderToStaticMarkup(<ForecastView data={d} locale={locale} t={translatorFor(locale)} />);

describe("ForecastView", () => {
  it.each(["fr", "ar"] as const)("shows the three dates, the reason and the method in %s", (locale) => {
    const html = render(locale, data([zone()]));
    for (const iso of ["2027-01-10", "2027-02-01", "2027-03-15"]) expect(html).toContain(formatDate(iso, locale));
    const m = locale === "fr" ? fr.charts.forecast : ar.charts.forecast;
    expect(html).toContain(m.reasons.missing_dates);
    expect(html).toContain('data-testid="forecast-method"');
    expect(html).toContain("42");
  });

  it("the simulated badge shows only when simulated, with the thin steps", () => {
    expect(render("fr", data([zone()]))).not.toContain('data-testid="forecast-simulated"');
    const html = render("fr", data([zone({ forecast: range({ simulated: true, label: "simulé", thin_steps: ["opened"] }) })]));
    expect(html).toContain('data-testid="forecast-simulated"');
    expect(html).toContain(fr.charts.simulated);
    expect(html).toContain(fr.status.opened);
    expect(render("ar", data([zone({ forecast: range({ simulated: true, label: "x", thin_steps: ["opened"] }) })]))).toContain(
      ar.charts.simulated,
    );
  });

  it.each(["fr", "ar"] as const)("a restricted reader sees no date and no zone in %s", (locale) => {
    const html = render(locale, data([], { risk_access: "restricted" }));
    expect(html).toContain((locale === "fr" ? fr : ar).charts.restricted);
    expect(html).not.toContain("<table");
    expect(html).not.toContain("<time");
  });

  it("an empty zone row shows noOpenLots and no date; no forecast lot shows noForecast", () => {
    const empty = zone({
      open_lots: 0,
      forecast: range({ lots: 1, forecast_lots: 0, not_forecast: { not_open: 1 }, p10: null, p50: null, p90: null }),
    });
    const html = render("fr", data([empty]));
    expect(html).toContain(fr.charts.forecast.noOpenLots);
    expect(html).not.toContain("<time");
    const none = zone({ forecast: range({ forecast_lots: 0, p10: null, p50: null, p90: null }) });
    expect(render("fr", data([none]))).toContain(fr.charts.forecast.noForecast);
  });

  it("no zone shows empty; null data shows unavailable; unlocated and unset are named", () => {
    expect(render("fr", data([]))).toContain(fr.charts.forecast.empty);
    expect(render("ar", null)).toContain(ar.charts.forecast.unavailableTitle);
    const html = render("fr", data([zone({ governorate: null, zone: "" })]));
    expect(html).toContain(fr.charts.forecast.unlocated);
    expect(html).toContain(fr.charts.forecast.unset);
  });
});
