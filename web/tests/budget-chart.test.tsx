import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { BudgetChart } from "@/components/rassed/budget-chart";
import { datumTexts, rowCellsFromHtml } from "@/components/rassed/data-table";
import type { AppLocale } from "@/i18n/routing";
import fr from "@/messages/fr.json";
import type { BudgetSeries } from "@/lib/rassed-phase-two";

import { charts } from "./phase-two-fixture";
import { pointsOf, translatorFor } from "./phase-two-render";

const render = (series: BudgetSeries, locale: AppLocale = "fr") =>
  renderToStaticMarkup(<BudgetChart series={series} locale={locale} t={translatorFor(locale)} />);

const series = () => charts().budget;

describe("budget chart", () => {
  it("test_two_cumulative_lines_that_never_fall", () => {
    const html = render(series());
    for (const name of ["committed", "paid"]) {
      const ys = pointsOf(html, name).map((p) => p[1]);
      expect(ys).toHaveLength(3);
      expect(ys[0]).toBeGreaterThanOrEqual(ys[1]);
      expect(ys[1]).toBeGreaterThanOrEqual(ys[2]);
    }
    const committed = pointsOf(html, "committed").map((p) => p[1]);
    const paid = pointsOf(html, "paid").map((p) => p[1]);
    expect(committed[2]).toBeLessThan(paid[2]);
  });

  it("test_badge_filters_note_and_undated_count", () => {
    const html = render(series());
    expect(html).toContain("simulé · contrats d’exemple");
    expect(html).toContain(fr.charts.phaseTwo.filtersNotApplied);
    expect(html).toContain("1 contrat sans date de démarrage");
    expect(render({ ...series(), undated: 0 })).not.toContain("sans date de démarrage");
  });

  it.each(["fr", "ar"] as const)("test_every_drawn_number_is_in_the_table (%s)", (locale) => {
    const html = render(series(), locale);
    const data = datumTexts(html);
    expect(data).toHaveLength(2);
    for (const { row, text } of data) {
      expect(row).toBe("2026-11");
      expect(rowCellsFromHtml(html, row)).toContain(text);
    }
    expect(html.match(/<tr data-row=/g)).toHaveLength(3);
  });

  it("test_the_end_values_are_the_platform_totals_not_a_client_sum", () => {
    const s = series();
    const html = render(s);
    const texts = datumTexts(html).map((d) => d.text);
    const nf = new Intl.NumberFormat("fr");
    expect(texts).toEqual([nf.format(s.committed_total), nf.format(s.paid_total)]);
  });

  it("test_no_point_draws_no_svg_but_keeps_the_undated_note", () => {
    const html = render({ ...series(), points: [], committed_total: 0, paid_total: 0, heading: { key: "budget.empty", params: {} } });
    expect(html).not.toContain("<svg");
    expect(html).toContain(fr.charts.headings.budget.empty);
    expect(html).toContain("sans date de démarrage");
  });
});
