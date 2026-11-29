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
  it("test_each_bar_carries_its_own_cap_never_a_shared_five_percent", () => {
    const html = render(chart());
    expect(num(html, "data-cap")).toEqual([9000, 125000, 4750]);
    expect(html).not.toContain("0.05");
    const marks = [...html.matchAll(/<line class="cap-mark"[^>]*y1="([\d.]+)"/g)].map((m) => Number(m[1]));
    expect(new Set(marks).size).toBe(3);
  });

  it("test_capped_contract_is_marked_and_the_ghost_shows_the_uncapped_amount", () => {
    const html = render(chart());
    expect([...html.matchAll(/data-capped="(true|false)"/g)].map((m) => m[1])).toEqual(["true", "false", "false"]);
    expect(html.match(/class="bar-penalty capped"/g)).toHaveLength(1);
    expect(num(html, "data-uncapped")).toEqual([29700, 67500, 0]);
    // the filled bar of the capped contract is shorter than its ghost
    const heights = [...html.matchAll(/<rect class="bar-(?:ghost|penalty)[^"]*"[^>]*height="([\d.]+)"/g)].map((m) => Number(m[1]));
    expect(heights[1]).toBeLessThan(heights[0]);
  });

  it("test_badge_total_and_filters_note", () => {
    const html = render(chart());
    expect(html).toContain("simulé · contrats d’exemple");
    expect(html).toContain(fr.charts.phaseTwo.filtersNotApplied);
    expect(html).toContain("76");
  });

  it.each(["fr", "ar"] as const)("test_every_drawn_number_is_in_the_table (%s)", (locale) => {
    const html = render(chart(), locale);
    const data = datumTexts(html);
    expect(data).toHaveLength(3);
    for (const { row, text } of data) expect(rowCellsFromHtml(html, row)).toContain(text);
    expect(rowCellsFromHtml(html, "S-03")).toHaveLength(7);
  });

  it("test_no_contract_draws_no_svg", () => {
    const html = render({ ...chart(), bars: [], total: 0, capped_contracts: 0, heading: { key: "penalties.empty", params: {} } });
    expect(html).not.toContain("<svg");
    expect(html).toContain(fr.charts.headings.penalties.empty);
    expect(html).toContain("simulé");
  });
});
