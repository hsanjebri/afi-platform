import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { datumTexts, rowCellsFromHtml } from "@/components/rassed/data-table";
import { PenaltyChart } from "@/components/rassed/penalty-chart";
import type { AppLocale } from "@/i18n/routing";
import fr from "@/messages/fr.json";
import type { PenaltyExposure } from "@/lib/rassed-phase-two";

import { charts } from "./phase-two-fixture";
import { translatorFor } from "./phase-two-render";

const render = (chart: PenaltyExposure, locale: AppLocale = "fr") =>
  renderToStaticMarkup(<PenaltyChart chart={chart} locale={locale} t={translatorFor(locale)} />);

const chart = () => charts().penalties;
const num = (html: string, attr: string) => [...html.matchAll(new RegExp(`${attr}="([\\d.]+)"`, "g"))].map((m) => Number(m[1]));

describe("penalty chart", () => {
  it("::draws shares and the cap mark from the payload", () => {
    const base = chart();
    const html = render({ ...base, bars: base.bars.map((b) => ({ ...b, cap_pct: 4 })) });
    expect(num(html, "data-cap-pct")).toEqual([4, 4, 4]);
    expect(num(html, "data-penalty-pct")).toEqual([5, 2.7, 0]);
    expect(num(html, "data-uncapped-pct")).toEqual([16.5, 2.7, 0]);
    expect(html).not.toContain("0.05");
    const marks = [...html.matchAll(/<line class="cap-mark"[^>]*y1="([\d.]+)"/g)].map((m) => Number(m[1]));
    expect(new Set(marks).size).toBe(1);
    // the axis follows the largest share, not a fixed 100
    expect(html).toContain(fr.charts.phaseTwo.penalties.axis);
    expect(html).not.toMatch(/>100</);
    const own = render(chart());
    expect(num(own, "data-cap-pct")).toEqual([5, 5, 5]);
    const ownMarks = [...own.matchAll(/<line class="cap-mark"[^>]*y1="([\d.]+)"/g)].map((m) => Number(m[1]));
    expect(marks[0]).not.toBe(ownMarks[0]);
  });

  it("test_capped_contract_is_marked_and_the_ghost_shows_the_uncapped_share", () => {
    const html = render(chart());
    expect([...html.matchAll(/data-capped="(true|false)"/g)].map((m) => m[1])).toEqual(["true", "false", "false"]);
    expect(html.match(/class="bar-penalty capped"/g)).toHaveLength(1);
    const heights = [...html.matchAll(/<rect class="bar-(?:ghost|penalty)[^"]*"[^>]*height="([\d.]+)"/g)].map((m) => Number(m[1]));
    expect(heights[1]).toBeLessThan(heights[0]);
  });

  it("::shows no TND amount", () => {
    for (const locale of ["fr", "ar"] as const) {
      const html = render(chart(), locale);
      expect(html).not.toContain("TND");
      expect(html).not.toContain("د.ت");
    }
  });

  it("::late count is not the contract count", () => {
    const html = render(chart());
    expect(html).toContain("2 en retard sur 4 contrats d’exemple");
    expect(html).not.toContain("4 en retard");
  });

  it("::counts not computable contracts", () => {
    const html = render(chart());
    expect(html).toContain("1 non calculables");
    const none = render({ ...chart(), not_computable: 0 });
    expect(none).toContain("0 non calculables");
  });

  it("test_badge_and_filters_note", () => {
    const html = render(chart());
    expect(html).toContain("simulé · contrats d’exemple");
    expect(html).toContain(fr.charts.phaseTwo.filtersNotApplied);
  });

  it.each(["fr", "ar"] as const)("test_every_drawn_number_is_in_the_table (%s)", (locale) => {
    const html = render(chart(), locale);
    const data = datumTexts(html);
    expect(data).toHaveLength(3);
    for (const { row, text } of data) expect(rowCellsFromHtml(html, row)).toContain(text);
    expect(rowCellsFromHtml(html, "S-03")).toHaveLength(7);
  });

  it("test_no_contract_draws_no_svg", () => {
    const html = render({ ...chart(), bars: [], contracts: 0, late_contracts: 0, capped_contracts: 0, not_computable: 0, heading: { key: "penalties.empty", params: {} } });
    expect(html).not.toContain("<svg");
    expect(html).toContain(fr.charts.headings.penalties.empty);
    expect(html).toContain("simulé");
  });

  it.each(["fr", "ar"] as const)("test_all_not_computable_keeps_the_counts_line_without_bars (%s)", (locale) => {
    const html = render({ ...chart(), bars: [], contracts: 3, late_contracts: 0, capped_contracts: 0, not_computable: 3 }, locale);
    const expected = translatorFor(locale)("charts.phaseTwo.penalties.counts", { late: 0, contracts: 3, notComputable: 3 });
    expect(html).toContain(expected);
    expect(html).not.toContain("<svg");
    expect(html).not.toContain("bar-penalty");
    expect(html).not.toContain("TND");
    expect(html).not.toContain("د.ت");
  });

  it("test_no_contract_at_all_has_no_counts_line", () => {
    const html = render({ ...chart(), bars: [], contracts: 0, late_contracts: 0, capped_contracts: 0, not_computable: 0, heading: { key: "penalties.empty", params: {} } });
    expect(html).not.toContain("chart-notes");
    expect(html).not.toContain("non calculables");
    expect(html).toContain(fr.charts.headings.penalties.empty);
  });
});
