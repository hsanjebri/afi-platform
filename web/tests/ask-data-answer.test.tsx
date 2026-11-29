import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { AskDataAnswer } from "@/app/[locale]/(rassed)/rassed/ask-data-answer";
import type { AppLocale } from "@/i18n/routing";
import type { AskAnswer, MetricInfo } from "@/lib/rassed-ask";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

import { translatorFor } from "./phase-two-render";

const metric = (id: MetricInfo["id"], over: Partial<MetricInfo> = {}): MetricInfo => ({
  id,
  name_fr: `Nom ${id}`,
  name_ar: `اسم ${id}`,
  definition_fr: `Définition ${id}`,
  definition_ar: `تعريف ${id}`,
  unit_fr: "appels d’offres",
  unit_ar: "صفقات",
  filters: [],
  risk: false,
  ...over,
});
const base = (over: Partial<AskAnswer> = {}): AskAnswer => ({
  status: "answered",
  as_of: "2026-11-29",
  metric: metric("late_tenders"),
  filters: { governorate: { code: 1, fr: "Sfax", ar: "صفاقس" }, zone: null, procedure: null, step: "opened", start: "2026-03", end: null },
  value: 7,
  lots: 7,
  forecast: null,
  label: null,
  unknown_terms: [],
  candidates: [],
  available_metrics: [],
  governorates: [],
  ...over,
});
const refused = (status: AskAnswer["status"], over: Partial<AskAnswer> = {}) =>
  base({ status, metric: null, value: null, lots: null, available_metrics: [metric("late_tenders"), metric("open_tenders")], ...over });
const render = (locale: AppLocale, a: AskAnswer) =>
  renderToStaticMarkup(<AskDataAnswer answer={a} locale={locale} t={translatorFor(locale)} />);

describe("AskDataAnswer", () => {
  it.each(["fr", "ar"] as const)("an answered question shows value, unit, definition, filters, as-of in %s", (locale) => {
    const html = render(locale, base());
    const m = locale === "fr" ? fr.askData : ar.askData;
    expect(html).toContain('data-testid="ask-value"');
    expect(html).toContain(locale === "fr" ? "Définition late_tenders" : "تعريف late_tenders");
    expect(html).toContain(locale === "fr" ? "Sfax" : "صفاقس");
    expect(html).toContain(m.filters);
    expect(html).toContain(m.observed);
    expect(html).toContain(m.asOf.split("{")[0].trim() || "2026");
  });

  it("a simulated forecast shows the three dates and the simulated label, not the observed one", () => {
    const forecast = {
      lots: 2,
      forecast_lots: 2,
      not_forecast: {},
      p10: "2027-01-10",
      p50: "2027-02-01",
      p90: "2027-03-15",
      simulated: true,
      label: "simulé",
      thin_steps: [],
    };
    const html = render("fr", base({ metric: metric("completion_forecast"), value: null, forecast }));
    expect(html).toContain('data-testid="ask-forecast"');
    expect(html).toContain(fr.charts.simulated);
    expect(html).not.toContain(`>${fr.askData.observed}<`);
    expect(html).not.toContain('data-testid="ask-value"');
  });

  it.each(["out_of_scope", "not_understood"] as const)("%s shows the metric list and no number", (status) => {
    const html = render("fr", refused(status, { unknown_terms: ["zorglub"] }));
    expect(html).toContain('data-testid="ask-metrics"');
    expect(html).toContain("Définition open_tenders");
    expect(html).toContain("zorglub");
    expect(html).not.toContain('data-testid="ask-value"');
    expect(html).not.toContain("<strong dir=\"ltr\">");
    expect(html).toContain(fr.askData.status[status]);
  });

  it("not_understood in Arabic shows the term as typed and the Arabic metric list", () => {
    const html = render("ar", refused("not_understood", { unknown_terms: ["كلمة"] }));
    expect(html).toContain("كلمة");
    expect(html).toContain("تعريف open_tenders");
    expect(html).toContain(ar.askData.status.not_understood);
  });

  it("unknown_place lists the governorates", () => {
    const governorates = [
      { code: 1, fr: "Tunis", ar: "تونس" },
      { code: 2, fr: "Sfax", ar: "صفاقس" },
    ];
    const html = render("fr", refused("unknown_place", { governorates }));
    expect(html).toContain('data-testid="ask-governorates"');
    expect(html).toContain("Tunis");
    expect(html).toContain("Sfax");
    expect(render("ar", refused("unknown_place", { governorates }))).toContain("صفاقس");
    expect(render("fr", refused("out_of_scope", { governorates }))).not.toContain('data-testid="ask-governorates"');
  });

  it("ambiguous shows the candidates", () => {
    const html = render("fr", refused("ambiguous", { candidates: ["Sfax Nord", "Sfax Sud"] }));
    expect(html).toContain("Sfax Nord");
    expect(html).toContain(fr.askData.candidates);
  });
});
