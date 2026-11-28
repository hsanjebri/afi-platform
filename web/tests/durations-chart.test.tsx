import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";

import { DurationsChart } from "@/components/rassed/durations-chart";
import { datumTexts, rowCellsFromHtml } from "@/components/rassed/data-table";
import type { AppLocale } from "@/i18n/routing";
import { intlLocale } from "@/lib/format";
import type { StepDuration, StepDurations } from "@/lib/rassed-dashboard";

function catalogue(locale: AppLocale) {
  return JSON.parse(readFileSync(new URL(`../messages/${locale}.json`, import.meta.url), "utf8"));
}

function translator(locale: AppLocale) {
  return createTranslator({
    locale: intlLocale(locale),
    messages: catalogue(locale),
    namespace: "charts" as never,
  }) as unknown as (key: string, values?: Record<string, number | string>) => string;
}

function step(name: string, over: Partial<StepDuration> = {}): StepDuration {
  return { step: name, cases: 0, thin: false, values: [], median: null, p25: null, p75: null, min: null, max: null, ...over };
}

const NAMES = ["opening", "sent_for_evaluation", "evaluation_report", "commission_submission", "board_date", "signature_date"];

const durations: StepDurations = {
  steps: [
    step("opening", { cases: 4, thin: true, values: [3, 8, 8, 21] }),
    step("sent_for_evaluation"),
    step("evaluation_report", { cases: 9, min: 2, p25: 5, median: 10, p75: 14, max: 40 }),
    step("commission_submission", { cases: 1, thin: true, values: [12] }),
    step("board_date", { cases: 6, min: 1, p25: 4, median: 6, p75: 9, max: 30 }),
    step("signature_date"),
  ],
  anomalies: [{ n: 77, step: "board_date", days: -3 }],
  thin_threshold: 5,
  heading: { key: "durations.slowest", params: { step: "evaluation_report", median: 10, cases: 9 } },
};

function render(data: StepDurations, locale: AppLocale = "fr") {
  return renderToStaticMarkup(<DurationsChart durations={data} locale={locale} t={translator(locale)} />);
}

function rowHtml(html: string, name: string): string {
  return new RegExp(`<g class="duration-row" data-step="${name}">[\\s\\S]*?</g>`).exec(html)![0];
}

const count = (text: string, needle: RegExp) => (text.match(needle) ?? []).length;

describe("DurationsChart", () => {
  const html = render(durations);

  it("renders the figure with one row per step and the case definition", () => {
    expect(html).toContain('data-testid="chart-durations"');
    expect(count(html, /<g class="duration-row"/g)).toBe(NAMES.length);
    expect(html).toContain("Un cas est un passage daté de l’étape par un marché.");
  });

  it("a thin step shows exactly values.length circles and no range", () => {
    const row = rowHtml(html, "opening");
    expect(count(row, /<circle/g)).toBe(4);
    expect(row).not.toContain("<rect");
    expect(count(rowHtml(html, "commission_submission"), /<circle/g)).toBe(1);
  });

  it("a step with enough cases draws a range rect, a median tick and whiskers", () => {
    const row = rowHtml(html, "evaluation_report");
    expect(count(row, /<rect/g)).toBe(1);
    expect(count(row, /class="median"/g)).toBe(1);
    expect(count(row, /class="whisker"/g)).toBe(1);
    expect(row).not.toContain("<circle");
  });

  it("a 0-case step has no mark but shows its count", () => {
    const row = rowHtml(html, "sent_for_evaluation");
    expect(row).not.toMatch(/<(circle|rect|line)/);
    expect(datumTexts(html).find((d) => d.row === "sent_for_evaluation")?.text).toBe("0");
    expect(rowCellsFromHtml(html, "sent_for_evaluation")[1]).toBe("0");
  });

  it("test_every_drawn_number_is_in_the_table", () => {
    const datums = datumTexts(html);
    expect(datums).toHaveLength(NAMES.length);
    for (const datum of datums) {
      expect(rowCellsFromHtml(html, datum.row)).toContain(datum.text);
    }
    expect(count(html, /<circle/g)).toBe(4 + 1);
    expect(rowCellsFromHtml(html, "opening")[7]).toBe("3, 8, 8, 21");
    expect(rowCellsFromHtml(html, "evaluation_report")).toEqual([
      "Rapport d’évaluation", "9", "2", "5", "10", "14", "40", "—",
    ]);
    expect(count(html, /<tr data-row=/g)).toBe(NAMES.length);
  });

  it("lists anomalies under the chart", () => {
    expect(html).toContain("Durées négatives écartées");
    expect(html).toContain('data-testid="duration-anomaly"');
    expect(html).toMatch(/77 · Date de la commission · -3/);
    expect(render({ ...durations, anomalies: [] })).not.toContain("duration-anomaly");
  });

  it("renders the heading from the catalogue", () => {
    expect(html).toContain("Étape la plus longue : Rapport d’évaluation");
  });

  it("ar mirrors the day axis", () => {
    const ar = render(durations, "ar");
    const cx = (page: string) =>
      [...rowHtml(page, "opening").matchAll(/cx="([\d.]+)"/g)].map((m) => Number(m[1]));
    const ltr = cx(html);
    const rtl = cx(ar);
    expect(rtl).toHaveLength(4);
    // smallest duration sits at the reading start: left in fr, right in ar
    expect(ltr[0]).toBeLessThan(ltr[3]);
    expect(rtl[0]).toBeGreaterThan(rtl[3]);
    // the step label anchors at the right in ar
    expect(rowHtml(ar, "opening")).toMatch(/class="label"[^>]*text-anchor="end"/);
    expect(rowHtml(html, "opening")).toMatch(/class="label"[^>]*text-anchor="start"/);
    expect(ar).toContain("المدة حسب المرحلة");
  });

  it("renders the empty heading with every step at 0", () => {
    const empty: StepDurations = {
      steps: NAMES.map((n) => step(n)),
      anomalies: [],
      thin_threshold: 5,
      heading: { key: "durations.empty", params: {} },
    };
    const page = render(empty);
    expect(page).toContain("Aucune durée observée.");
    expect(count(page, /<(circle|rect)/g)).toBe(0);
    expect(datumTexts(page).map((d) => d.text)).toEqual(NAMES.map(() => "0"));
  });
});
