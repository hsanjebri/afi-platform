import { createTranslator } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { datumTexts, rowCellsFromHtml } from "@/components/rassed/data-table";
import { SignedChart } from "@/components/rassed/signed-chart";
import type { AppLocale } from "@/i18n/routing";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import type { MonthPoint, SignedSeries } from "@/lib/rassed-dashboard";

const messages = { fr, ar } as const;

function render(series: SignedSeries, locale: AppLocale): string {
  const translator = createTranslator({ locale, messages: messages[locale] as never }) as unknown as (
    key: string,
    values?: Record<string, string | number>,
  ) => string;
  return renderToStaticMarkup(<SignedChart series={series} locale={locale} t={translator} />);
}

function point(month: string, planned_cum: number, approved_cum: number, signed_cum: number): MonthPoint {
  return { month, planned: 1, approved: 1, signed: 1, planned_cum, approved_cum, signed_cum };
}

function series(overrides: Partial<SignedSeries> = {}): SignedSeries {
  return {
    months: [
      point("2026-01", 2, 1, 0),
      point("2026-02", 5, 3, 1),
      point("2026-03", 1234, 4, 2),
      point("2026-04", 1500, 6, 3),
    ],
    reference_month: "2026-04",
    consultations_excluded: 0,
    plan_lines_without_month: 0,
    plan_lines_unlinked_excluded: 0,
    plan_lines_without_publish_month: 0,
    approved_without_signature: 0,
    heading: { key: "signed.progress", params: { signed: 3, plannedToDate: 1500, atMonth: "2026-04" } },
    ...overrides,
  };
}

const pointsOf = (html: string, name: string): [number, number][] => {
  const tag = new RegExp(`<polyline[^>]*data-series="${name}"[^>]*>`).exec(html)![0];
  return /points="([^"]*)"/
    .exec(tag)![1]
    .split(" ")
    .map((p) => p.split(",").map(Number) as [number, number]);
};

describe("SignedChart", () => {
  it("draws one vertex per month on each of the three polylines", () => {
    const html = render(series(), "fr");
    expect(html).toContain('data-testid="chart-signed"');
    expect(html.match(/<polyline/g)).toHaveLength(3);
    for (const name of ["planned", "approved", "signed"]) expect(pointsOf(html, name)).toHaveLength(4);
    expect(html).toMatch(/<polyline[^>]*data-series="planned"[^>]*stroke-dasharray="6 4"/);
  });

  it.each(["fr", "ar"] as const)("test_every_drawn_number_is_in_the_table (%s)", (locale) => {
    const html = render(series(), locale);
    const data = datumTexts(html);
    expect(data).toHaveLength(3);
    for (const { row, text } of data) {
      expect(row).toBe("2026-04");
      expect(rowCellsFromHtml(html, row)).toContain(text);
    }
    expect(rowCellsFromHtml(html, "2026-04")).toHaveLength(7);
    expect(html.match(/<tr data-row=/g)).toHaveLength(4);
  });

  it("shows the heading, the unit note and the see-the-data table", () => {
    const html = render(series(), "fr");
    expect(html).toContain("3 lots signés sur 1");
    expect(html).toContain(fr.charts.signed.unitNote);
    expect(html).toContain(fr.charts.seeData);
  });

  it("draws no SVG and no table for an empty series but keeps the heading and notes", () => {
    const html = render(
      series({ months: [], heading: { key: "signed.empty", params: {} }, consultations_excluded: 2 }),
      "fr",
    );
    expect(html).not.toContain("<svg");
    expect(html).not.toContain("<table");
    expect(html).toContain(fr.charts.headings.signed.empty);
    expect(html).toContain("2 consultations exclues");
  });

  it("test_planned_only_draws_the_planned_line_and_flat_zero_lines", () => {
    const months = ["2026-01", "2026-02", "2026-03"].map((m, i) => ({
      month: m,
      planned: 2,
      approved: 0,
      signed: 0,
      planned_cum: 2 * (i + 1),
      approved_cum: 0,
      signed_cum: 0,
    }));
    const html = render(
      series({ months, heading: { key: "signed.noTrackedLots", params: { plannedToDate: 6, atMonth: "2026-03" } } }),
      "fr",
    );
    const planned = pointsOf(html, "planned").map((p) => p[1]);
    expect(planned[0]).toBeGreaterThan(planned[2]);
    for (const name of ["approved", "signed"]) {
      const ys = pointsOf(html, name).map((p) => p[1]);
      expect(ys).toHaveLength(3);
      expect(new Set(ys).size).toBe(1);
      expect(ys[0]).toBeGreaterThan(planned[2]);
    }
    expect(html).toContain("6 lots prévus");
  });

  it("lists each note only when its count is positive, the finding marked", () => {
    const none = render(series(), "fr");
    expect(none).not.toContain("chart-notes");
    const html = render(
      series({
        consultations_excluded: 1,
        plan_lines_without_month: 2,
        plan_lines_unlinked_excluded: 3,
        approved_without_signature: 4,
      }),
      "fr",
    );
    expect(html).toContain("1 consultation exclue");
    expect(html).toContain("2 lignes du plan sans mois prévu");
    expect(html).toContain("3 lignes du plan sans lien");
    expect(html).toMatch(/class="finding">4 lots approuvés sans date de signature/);
  });

  it("shows the plan lines without a publish month only when there are some", () => {
    expect(render(series(), "fr")).not.toContain("mois de publication");
    expect(render(series({ plan_lines_without_publish_month: 1 }), "fr")).toContain(
      "1 ligne du plan sans mois de publication",
    );
    expect(render(series({ plan_lines_without_publish_month: 3 }), "fr")).toContain(
      "3 lignes du plan sans mois de publication",
    );
    expect(render(series({ plan_lines_without_publish_month: 2 }), "ar")).toContain("سطران من المخطط بلا شهر نشر");
    expect(render(series(), "ar")).not.toContain("بلا شهر نشر");
  });

  it("test_rtl_first_month_is_to_the_right_of_the_last", () => {
    const rtl = pointsOf(render(series(), "ar"), "signed");
    expect(rtl[0][0]).toBeGreaterThan(rtl[3][0]);
    const ltr = pointsOf(render(series(), "fr"), "signed");
    expect(ltr[0][0]).toBeLessThan(ltr[3][0]);
    expect(render(series(), "ar")).toContain('data-dir="rtl"');
  });

  it("is a server component", () => {
    expect(SignedChart.toString()).not.toContain("use client");
  });
});
