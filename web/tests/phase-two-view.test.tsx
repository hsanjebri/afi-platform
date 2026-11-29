import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { PhaseTwoView } from "@/components/rassed/phase-two-view";
import type { AppLocale } from "@/i18n/routing";
import fr from "@/messages/fr.json";
import { parseLoadPlan, type LoadPlan, type PhaseTwoCharts } from "@/lib/rassed-phase-two";

import { charts } from "./phase-two-fixture";
import { translatorFor } from "./phase-two-render";

const render = (data: PhaseTwoCharts | null, plan: LoadPlan = "optimised", locale: AppLocale = "fr", current = {}) =>
  renderToStaticMarkup(<PhaseTwoView data={data} plan={plan} current={current} locale={locale} t={translatorFor(locale)} />);

describe("phase 2 section", () => {
  it("test_section_draws_the_four_charts_with_their_own_badges", () => {
    const html = render(charts());
    for (const id of ["chart-committee", "chart-penalties", "chart-budget", "chart-zones"]) expect(html).toContain(`data-testid="${id}"`);
    expect(html.match(/simulé · /g)).toHaveLength(3);
    expect(html.match(new RegExp(fr.charts.phaseTwo.filtersNotApplied, "g"))).toHaveLength(3);
  });

  it("test_unreadable_answer_replaces_only_the_section_with_a_notice", () => {
    const html = render(null);
    expect(html).toContain('data-testid="phase-two-unavailable"');
    expect(html).toContain(fr.charts.phaseTwo.unavailableTitle);
    expect(html).not.toContain("<svg");
  });

  it("test_plan_links_keep_the_filters_and_the_current_practice_toggle_is_a_page_choice", () => {
    const html = render(charts(), "optimised", "fr", { zone: "Z1", step: "launch" });
    expect(html).toContain('href="/fr/rassed?zone=Z1&amp;step=launch&amp;load_plan=current_practice"');
    expect(html).toContain('href="/fr/rassed?zone=Z1&amp;step=launch"');
  });

  it("test_restricted_reader_gets_no_committee_chart_but_the_others", () => {
    const html = render({ ...charts(), committee_load: null, committee_load_status: "restricted" });
    expect(html).toContain(fr.charts.phaseTwo.committee.restricted);
    expect(html).toContain('data-testid="chart-penalties"');
  });

  it("test_load_plan_param_only_accepts_current_practice", () => {
    expect(parseLoadPlan("current_practice")).toBe("current_practice");
    expect(parseLoadPlan(["current_practice", "x"])).toBe("current_practice");
    for (const v of [undefined, "", "optimised", "x"]) expect(parseLoadPlan(v)).toBe("optimised");
  });
});
