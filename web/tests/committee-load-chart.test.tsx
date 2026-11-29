import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { CommitteeLoadChart } from "@/components/rassed/committee-load-chart";
import { datumTexts, rowCellsFromHtml } from "@/components/rassed/data-table";
import type { AppLocale } from "@/i18n/routing";
import fr from "@/messages/fr.json";
import type { CommitteeLoad, CommitteeStatus, LoadPlan } from "@/lib/rassed-phase-two";

import { charts } from "./phase-two-fixture";
import { pointsOf, translatorFor } from "./phase-two-render";

const hrefs = { optimised: "?plan=optimised", current_practice: "?plan=current" };

function render(
  load: CommitteeLoad | null,
  locale: AppLocale = "fr",
  plan: LoadPlan = "optimised",
  status: CommitteeStatus = "computed",
): string {
  return renderToStaticMarkup(
    <CommitteeLoadChart load={load} status={status} plan={plan} hrefs={hrefs} locale={locale} t={translatorFor(locale)} />,
  );
}

const load = () => charts().committee_load!;

describe("committee load chart", () => {
  it("test_full_session_is_highlighted_and_the_capacity_line_steps", () => {
    const html = render(load());
    expect([...html.matchAll(/data-full="(true|false)"/g)].map((m) => m[1])).toEqual(["true", "false", "false"]);
    expect(html.match(/class="bar-used full"/g)).toHaveLength(1);
    // capacities 5, 3, 5: the line holds each level across its band and steps between them
    const ys = pointsOf(html, "capacity").map((p) => p[1]);
    expect(ys).toHaveLength(6);
    expect(ys[0]).toBe(ys[1]);
    expect(ys[2]).toBe(ys[3]);
    expect(ys[1]).toBeLessThan(ys[2]);
    expect(ys[4]).toBe(ys[0]);
    const xs = pointsOf(html, "capacity").map((p) => p[0]);
    expect(xs[1]).toBe(xs[2]);
  });

  it("test_current_practice_shows_its_own_sessions", () => {
    const html = render(load(), "fr", "current_practice");
    expect(html.match(/<rect class="bar-used/g)).toHaveLength(4);
    expect(html.match(/class="bar-used full"/g)).toHaveLength(3);
  });

  it("test_empty_comparison_disables_the_current_practice_link", () => {
    const base = load();
    const html = render({ ...base, current_practice: [] });
    expect(html).not.toContain('data-plan="current_practice"');
    expect(html).toContain('aria-disabled="true"');
    expect(html).toContain(fr.charts.phaseTwo.committee.noComparison);
    expect(html).toContain('data-plan="optimised"');
  });

  it("test_badge_and_assumption_and_filters_note", () => {
    const html = render(load());
    expect(html).toContain("simulé · calendrier supposé");
    expect(html).toContain(fr.charts.phaseTwo.filtersNotApplied);
    expect(html).toContain("tous les 14 jours");
  });

  it.each(["fr", "ar"] as const)("test_every_drawn_number_is_in_the_table (%s)", (locale) => {
    const html = render(load(), locale);
    const data = datumTexts(html);
    expect(data).toHaveLength(3);
    for (const { row, text } of data) expect(rowCellsFromHtml(html, row)).toContain(text);
    expect(html.match(/<tr data-row=/g)).toHaveLength(3);
  });

  it("test_rtl_mirrors_the_first_session_to_the_right", () => {
    const first = (html: string) => pointsOf(html, "capacity")[0][0];
    expect(first(render(load(), "ar"))).toBeGreaterThan(first(render(load(), "fr")));
    expect(render(load(), "ar")).toContain('data-dir="rtl"');
  });

  it("test_restricted_reader_sees_a_notice_and_no_chart", () => {
    const html = render(null, "fr", "optimised", "restricted");
    expect(html).not.toContain("<svg");
    expect(html).toContain(fr.charts.phaseTwo.committee.restricted);
  });

  it("test_unavailable_solver_says_so_without_a_chart", () => {
    const html = render(null, "fr", "optimised", "unavailable");
    expect(html).not.toContain("<svg");
    expect(html).toContain(fr.charts.phaseTwo.committee.unavailable);
  });

  it("test_no_session_keeps_heading_and_assumption_without_svg", () => {
    const html = render({ ...load(), optimised: [], full_sessions: 0, heading: { key: "committeeLoad.empty", params: {} } });
    expect(html).not.toContain("<svg");
    expect(html).toContain(fr.charts.headings.committeeLoad.empty);
    expect(html).toContain("tous les 14 jours");
  });
});
