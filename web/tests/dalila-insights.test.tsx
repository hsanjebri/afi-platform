import { createTranslator } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({
  locale: "fr",
  payload: null as unknown,
  fail: false,
  failPhaseTwo: false,
  calls: [] as string[],
}));
const PHASE_TWO = {
  day_from: "2026-11-01",
  day_to: "2026-11-27",
  min_sessions: 5,
  journey: [],
  language: [],
  channel: { status: "not_collected", cells: [] },
  incentives: { status: "not_collected", cells: [] },
};

vi.mock("next-intl/server", async () => {
  const { createTranslator } = await import("next-intl");
  const fr = (await import("@/messages/fr.json")).default;
  const ar = (await import("@/messages/ar.json")).default;
  return {
    getLocale: async () => state.locale,
    getTranslations: async (namespace: string) =>
      createTranslator({ locale: state.locale, messages: state.locale === "ar" ? ar : fr, namespace } as never),
  };
});

vi.mock("@/lib/api", () => {
  class ApiUnavailable extends Error {}
  return {
    ApiUnavailable,
    apiGet: async (path: string) => {
      state.calls.push(path);
      if (path.startsWith("/dashboard/dalila/phase-two")) {
        if (state.fail || state.failPhaseTwo) throw new ApiUnavailable("down");
        return PHASE_TWO;
      }
      if (state.fail) throw new ApiUnavailable("down");
      return state.payload;
    },
  };
});

import Page from "@/app/[locale]/(dalila)/dalila/insights/page";
import { InsightsDemandSupply } from "@/components/dalila/insights-demand-supply";
import { InsightsSectorTrends } from "@/components/dalila/insights-sector-trends";
import { InsightsTrends } from "@/components/dalila/insights-trends";
import { InsightsUnanswered } from "@/components/dalila/insights-unanswered";
import {
  NOT_SHOWN,
  bandLabelKey,
  daysWithCells,
  fillGrid,
  formatRate,
  parseWindowQuery,
  sortZonesByGap,
  valuesOf,
  windowDays,
  type DalilaCell,
  type DalilaDashboard,
  type DemandSupplyRow,
} from "@/lib/dalila-insights";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

type TestLocale = "fr" | "ar";

const cell = (day: string, value: string, n_events = 7): DalilaCell => ({ day, value, n_events, n_sessions: 5 });
const zone = (zone_code: number, demand_searches: number | null, supply_lots: number): DemandSupplyRow => ({
  zone_code,
  zone_name_fr: null,
  zone_name_ar: null,
  supply_lots,
  supply_area_m2: 1000 * supply_lots,
  supply_area_missing: 0,
  demand_searches,
  released_days: demand_searches === null ? 0 : 1,
});

function dashboard(over: Partial<DalilaDashboard> = {}): DalilaDashboard {
  return {
    day_from: "2026-11-01",
    day_to: "2026-11-03",
    min_sessions: 5,
    demand_supply: { supply_basis: "all_lots_state_uninterpreted", rows: [zone(1, 12, 4), zone(2, null, 3)] },
    unmet_demand: {
      daily_total: [cell("2026-11-01", "total", 9)],
      by_zone: [cell("2026-11-01", "1", 9)],
      by_governorate: [],
      by_area_band: [cell("2026-11-02", "lt_1000", 6)],
      by_outcome: [cell("2026-11-01", "none_found", 6)],
    },
    sector_trends: {
      basis: "sector",
      sector_captured: true,
      labels: [{ code: "agri", label_fr: "Agriculture", label_ar: "الفلاحة" }],
      cells: [cell("2026-11-01", "agri", 8), cell("2026-11-01", "other", 6), cell("2026-11-01", "zz_gone", 5)],
    },
    governorate_trends: { basis: "governorate", cells: [cell("2026-11-01", "11", 8)] },
    unanswered: {
      by_outcome: [],
      days: [
        { day: "2026-11-01", unanswered: 3, turns: 30, rate: 0.1 },
        { day: "2026-11-02", unanswered: null, turns: 40, rate: null },
      ],
    },
    ...over,
  };
}

async function renderPage(locale: TestLocale, payload: DalilaDashboard = dashboard()) {
  state.locale = locale;
  state.payload = payload;
  state.fail = false;
  return renderToStaticMarkup(await Page({ searchParams: Promise.resolve({}) } as never));
}

const translator = (locale: TestLocale) =>
  createTranslator({ locale, messages: locale === "ar" ? ar : fr, namespace: "dalilaInsights" }) as never;

beforeEach(() => {
  state.calls = [];
  state.failPhaseTwo = false;
});

describe("fillGrid", () => {
  it("fillGrid_marks_missing_as_not_shown_never_zero", () => {
    const grid = fillGrid([cell("2026-11-01", "a", 7)], ["2026-11-01", "2026-11-02"], ["a", "b"]);
    expect(grid[0]![0]).toMatchObject({ n_events: 7 });
    expect(grid[0]![1]).toBe(NOT_SHOWN);
    expect(grid[1]).toEqual([NOT_SHOWN, NOT_SHOWN]);
    expect(JSON.stringify(grid)).not.toContain('"n_events":0');
  });

  it("renders_a_missing_cell_as_not_shown_text_and_no_zero", async () => {
    const html = renderToStaticMarkup(
      <InsightsTrends data={dashboard().governorate_trends} days={windowDays("2026-11-01", "2026-11-03")} locale="fr" t={translator("fr")} />,
    );
    // 1 released cell out of 3 days: two "non affiché", the released count, and never a 0.
    expect(html.split('data-testid="not-shown"').length - 1).toBe(2);
    expect(html).toContain(fr.dalilaInsights.notShown);
    expect(html).not.toMatch(/<td><span class="insights-count">0<\/span>/);
    expect(html).not.toMatch(/<td>0<\/td>/);
  });
});

describe("rates and unanswered", () => {
  it("rate_null_renders_not_shown", () => {
    expect(formatRate(null, "fr")).toBe(NOT_SHOWN);
    expect(formatRate(0, "fr")).not.toBe(NOT_SHOWN);
    const html = renderToStaticMarkup(<InsightsUnanswered data={dashboard().unanswered} locale="fr" t={translator("fr")} />);
    const rates = [...html.matchAll(/data-testid="unanswered-rate">(.*?)<\/td>/g)].map((m) => m[1]!);
    expect(rates).toHaveLength(2);
    expect(rates[0]).toContain("10");
    expect(rates[1]).toContain(fr.dalilaInsights.notShown);
    expect(rates[1]).not.toMatch(/\b0\b/);
  });

  it("a_zero_rate_is_shown_as_zero_percent_not_hidden", () => {
    const data = { by_outcome: [], days: [{ day: "2026-11-01", unanswered: 0, turns: 30, rate: 0 }] };
    const html = renderToStaticMarkup(<InsightsUnanswered data={data} locale="fr" t={translator("fr")} />);
    expect(html).toMatch(/unanswered-rate">[^<]*0[^<]*%/);
  });
});

describe("sector view", () => {
  const sector = (locale: TestLocale, data = dashboard().sector_trends, days: readonly string[] = []) =>
    renderToStaticMarkup(<InsightsSectorTrends data={data} days={days} locale={locale} t={translator(locale)} />);

  it("sector_view_renders_labels_by_locale", () => {
    expect(sector("fr")).toContain(">Agriculture<");
    expect(sector("ar")).toContain(">الفلاحة<");
  });

  it("sector_view_labels_reserved_codes_from_messages", () => {
    expect(sector("fr")).toContain(fr.dalilaInsights.sectorTrends.codes.other);
    expect(sector("ar")).toContain(ar.dalilaInsights.sectorTrends.codes.other);
  });

  it("sector_view_missing_cell_is_not_shown_never_zero", () => {
    const html = sector("fr", dashboard().sector_trends, windowDays("2026-11-01", "2026-11-03"));
    // 3 sector rows x 3 days = 9 grid cells, 3 released: 6 "not shown".
    expect(html.split('data-testid="not-shown"').length - 1).toBe(6);
    expect(html).not.toMatch(/<td><span class="insights-count">0<\/span>/);
  });

  it("sector_view_withheld_day_shows_nothing_partial", () => {
    const data = { ...dashboard().sector_trends, cells: [] };
    const html = sector("fr", data, windowDays("2026-11-01", "2026-11-02"));
    expect(html).toContain(fr.dalilaInsights.sectorTrends.empty.replace("'", "&#x27;"));
    expect(html).not.toContain("insights-count");
  });

  it("sector_view_unknown_code_falls_back_to_code", () => {
    expect(sector("fr")).toContain(">zz_gone<");
  });

  it("governorate_view_still_renders", async () => {
    const html = await renderPage("fr");
    expect(html).toContain('data-testid="insights-trends"');
    expect(html).toContain('data-testid="insights-sector-trends"');
    expect(html.indexOf("insights-sector-trends")).toBeLessThan(html.indexOf('data-testid="insights-trends"'));
    expect(html).toContain(fr.dalilaInsights.trends.title);
  });
});

describe("notices", () => {
  it("sector_view_shows_not_captured_notice", () => {
    const data = { ...dashboard().sector_trends, sector_captured: false, labels: [], cells: [] };
    const html = renderToStaticMarkup(<InsightsSectorTrends data={data} days={[]} locale="fr" t={translator("fr")} />);
    expect(html).toContain('data-testid="sector-not-captured"');
    expect(html).toContain(fr.dalilaInsights.sectorTrends.notCaptured);
    expect(html).toContain(fr.dalilaInsights.sectorTrends.empty.replace("'", "&#x27;"));
    const captured = renderToStaticMarkup(
      <InsightsSectorTrends data={dashboard().sector_trends} days={[]} locale="fr" t={translator("fr")} />,
    );
    expect(captured).not.toContain('data-testid="sector-not-captured"');
  });

  it("supply_basis_notice_rendered", () => {
    const html = renderToStaticMarkup(
      <InsightsDemandSupply data={dashboard().demand_supply} locale="fr" t={translator("fr")} />,
    );
    expect(html).toContain('data-testid="supply-basis-notice"');
    expect(html).toContain('data-basis="all_lots_state_uninterpreted"');
    expect(html).toContain(fr.dalilaInsights.demandSupply.supplyBasis);
  });

  it.each(["fr", "ar"] as const)("withheld_breakdown_is_an_empty_note_not_an_error_nor_zero (%s)", (locale) => {
    const catalogue = locale === "fr" ? fr : ar;
    const html = renderToStaticMarkup(
      <InsightsTrends data={{ basis: "x", sector_captured: false, cells: [] } as never} days={windowDays("2026-11-01", "2026-11-03")} locale={locale} t={translator(locale)} />,
    );
    expect(html).toContain(catalogue.dalilaInsights.trends.empty);
    expect(html).not.toContain('data-testid="insights-count"');          // no invented figure, never a 0
    expect(html).not.toMatch(/>0</);
    expect(html).not.toContain("error");
  });

  it.each([fr, ar])("min_sessions_notice_says_the_whole_breakdown_is_masked", (catalogue) => {
    const text = catalogue.dalilaInsights.minSessions;
    expect(text.split("{min}").length - 1).toBe(2);                    // the rule and the masked-breakdown note
  });

  it("min_sessions_notice_shows_5", async () => {
    const html = await renderPage("fr");
    const notice = /data-testid="min-sessions-notice"[^>]*>([^<]*)</.exec(html);
    expect(notice?.[1]).toBe(fr.dalilaInsights.minSessions.replaceAll("{min}", "5"));
    expect(notice?.[1]).toContain("5");
  });
});

describe("page", () => {
  it("ar_renders_rtl", async () => {
    const html = await renderPage("ar");
    expect(html).toContain('data-testid="dalila-insights"');
    expect(/<div[^>]*data-testid="dalila-insights"[^>]*dir="rtl"/.test(html) || /dir="rtl"[^>]*data-testid="dalila-insights"/.test(html)).toBe(true);
    expect(html).toContain(ar.dalilaInsights.title);
    expect(html).toContain(ar.dalilaInsights.sectorTrends.title);
    expect(html).toContain("الفلاحة");
    expect(html).toContain(ar.dalilaInsights.notShown);
    const fr_html = await renderPage("fr");
    expect(fr_html).toContain('dir="ltr"');
    expect(fr_html).not.toContain('dir="rtl"');
  });

  it("calls_only_the_two_dalila_routes_and_passes_a_clean_window", async () => {
    state.locale = "fr";
    state.payload = dashboard();
    state.fail = false;
    await Page({
      searchParams: Promise.resolve({ start: "2026-11-01", end: "not-a-date", extra: "x" }),
    } as never);
    expect(state.calls).toEqual(["/dashboard/dalila?start=2026-11-01", "/dashboard/dalila/phase-two?day_from=2026-11-01"]);
  });

  it("shows_the_unavailable_notice_instead_of_zeros_when_the_api_is_down", async () => {
    state.locale = "fr";
    state.fail = true;
    const html = renderToStaticMarkup(await Page({ searchParams: Promise.resolve({}) } as never));
    expect(html).toContain(fr.dalilaInsights.unavailableTitle);
    expect(html).not.toContain('data-testid="dalila-insights"');
  });
});

describe("phase 2 on the page", () => {
  it("renders_the_four_phase_two_views_after_the_first_four", async () => {
    const html = await renderPage("fr");
    for (const id of ["insights-journey", "insights-language", "insights-channel", "insights-incentives"])
      expect(html).toContain(`data-testid="${id}"`);
    expect(html.indexOf("insights-unanswered")).toBeLessThan(html.indexOf("insights-journey"));
    expect(html).toContain('data-testid="incentives-not-collected"');
  });

  it("keeps_the_first_four_views_when_only_phase_two_is_down", async () => {
    state.locale = "fr";
    state.payload = dashboard();
    state.fail = false;
    state.failPhaseTwo = true;
    const html = renderToStaticMarkup(await Page({ searchParams: Promise.resolve({}) } as never));
    expect(html).toContain('data-testid="dalila-insights"');
    expect(html).toContain('data-testid="phase-two-unavailable"');
    expect(html).not.toContain('data-testid="insights-journey"');
  });

  it("ar_phase_two_renders_rtl_with_arabic_copy", async () => {
    const html = await renderPage("ar");
    expect(html).toContain('dir="rtl"');
    expect(html).toContain(ar.dalilaInsights.phaseTwo.journey.title);
  });
});

describe("helpers", () => {
  it("sorts_the_widest_gap_first_and_unreleased_demand_last", () => {
    const rows = [zone(3, null, 5), zone(1, 10, 5), zone(2, 3, 0), zone(4, 40, 4)];
    expect(sortZonesByGap(rows).map((r) => r.zone_code)).toEqual([2, 4, 1, 3]);
  });

  it("windowDays_counts_both_ends_and_refuses_a_reversed_or_over_long_window", () => {
    expect(windowDays("2026-11-01", "2026-11-03")).toEqual(["2026-11-01", "2026-11-02", "2026-11-03"]);
    expect(windowDays("2026-11-03", "2026-11-01")).toEqual([]);
    expect(windowDays("2025-11-27", "2026-11-27")).toHaveLength(366);
    expect(windowDays("2025-11-26", "2026-11-27")).toEqual([]);
  });

  it("parseWindowQuery_keeps_only_iso_days", () => {
    expect(parseWindowQuery({ start: "2026-02-30x", end: "2026-11-03" }).toString()).toBe("end=2026-11-03");
    expect(parseWindowQuery({ start: ["2026-11-01", "x"] }).toString()).toBe("start=2026-11-01");
    expect(parseWindowQuery({}).toString()).toBe("");
  });

  it("an_unknown_band_reads_as_unknown_and_values_sort_numerically", () => {
    expect(bandLabelKey("lt_1000")).toBe("bands.lt_1000");
    expect(bandLabelKey("surprise")).toBe("bands.unknown");
    expect(valuesOf([cell("d", "10"), cell("d", "9"), cell("e", "9")])).toEqual(["9", "10"]);
    expect(daysWithCells([cell("2026-11-02", "a"), cell("2026-11-01", "a")])).toEqual(["2026-11-01", "2026-11-02"]);
  });
});
