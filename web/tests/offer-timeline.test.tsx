import { createTranslator } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { datumTexts, rowCellsFromHtml } from "@/components/rassed/data-table";
import { OfferTimeline } from "@/components/rassed/offer-timeline";
import type { AppLocale } from "@/i18n/routing";
import { formatNumber, intlLocale } from "@/lib/format";
import type {
  OfferTimeline as Series,
  RiskAccess,
  SimulationSnapshot,
  TimelineRow,
  UndatedLot,
} from "@/lib/rassed-dashboard";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const catalogues = { fr, ar } as const;

function translator(locale: AppLocale) {
  return createTranslator({
    locale: intlLocale(locale),
    messages: catalogues[locale] as never,
    namespace: "charts" as never,
  }) as unknown as (key: string, values?: Record<string, number | string>) => string;
}

const TODAY = "2026-11-27";

function row(id: string, patch: Partial<TimelineRow> = {}): TimelineRow {
  return {
    lot_id: id,
    n: 900 + Number(id.replace(/\D/g, "") || 0),
    lot_index: 1,
    reference: null,
    status: "open",
    opening: "2026-09-01",
    j120: "2026-12-31",
    days_left: 34,
    expired: false,
    overrun_days: 0,
    risk_status: "computed",
    band: null,
    risk: 0.5,
    risk_display: "50 %",
    ...patch,
  };
}

const straddling = row("L1", {
  band: {
    p10: "2026-12-20",
    p50: "2026-12-31",
    p90: "2027-01-10",
    before_j120: { start: "2026-12-20", end: "2026-12-31" },
    after_j120: { start: "2027-01-01", end: "2027-01-10" },
    label: "simulé",
  },
});
const before = row("L2", {
  band: {
    p10: "2026-12-01",
    p50: "2026-12-08",
    p90: "2026-12-15",
    before_j120: { start: "2026-12-01", end: "2026-12-15" },
    after_j120: null,
    label: "simulé",
  },
});
const after = row("L3", {
  band: {
    p10: "2027-01-05",
    p50: "2027-01-12",
    p90: "2027-01-20",
    before_j120: null,
    after_j120: { start: "2027-01-05", end: "2027-01-20" },
    label: "simulé",
  },
});
const expired = row("L4", {
  opening: "2026-07-01",
  j120: "2026-10-30",
  days_left: -28,
  expired: true,
  overrun_days: 28,
  risk_status: "expired",
  risk: null,
  risk_display: null,
});
const failed = row("L5", { risk_status: "simulation_failed", risk: null, risk_display: null });
const undatedLot: UndatedLot = {
  lot_id: "U1",
  n: 777,
  lot_index: null,
  reference: null,
  status: "open",
  reason: "missing_dates",
};

const heading = { key: "timeline.noneExpired", params: { total: 5 } } as const;

function series(rows: TimelineRow[], undated: UndatedLot[] = [], patch: Partial<Series> = {}): Series {
  return {
    rows,
    undated,
    today: TODAY,
    domain_start: "2026-07-01",
    domain_end: "2027-01-31",
    heading: { ...heading, params: { total: rows.length } },
    ...patch,
  };
}

const snapshot: SimulationSnapshot = {
  label: "simulé",
  as_of: TODAY,
  seed: 42,
  n_runs: 10000,
  thin_steps: [],
  lots_simulated: 3,
};

function render(
  s: Series,
  locale: AppLocale = "fr",
  access: RiskAccess = "full",
  simulation: SimulationSnapshot | null = snapshot,
): string {
  return renderToStaticMarkup(
    <OfferTimeline series={s} simulation={simulation} riskAccess={access} locale={locale} t={translator(locale)} />,
  );
}

function tag(html: string, testid: string): string {
  const found = new RegExp(`<[a-z]+[^>]*data-testid="${testid}"[^>]*>`).exec(html);
  if (!found) throw new Error(`no element ${testid}`);
  return found[0];
}

function num(html: string, testid: string, name: string): number {
  const found = new RegExp(`\\s${name}="([^"]*)"`).exec(tag(html, testid));
  if (!found) throw new Error(`no ${name} on ${testid}`);
  return Number(found[1]);
}

const count = (html: string, re: RegExp) => (html.match(re) ?? []).length;

describe("OfferTimeline", () => {
  it("empty series renders the empty heading and no SVG", () => {
    const html = render(series([], [], { heading: { key: "timeline.empty", params: {} }, domain_start: null, domain_end: null }));
    expect(html).toContain(fr.charts.headings.timeline.empty);
    expect(html).not.toContain("<svg");
    expect(html).toContain('data-testid="chart-timeline"');
  });

  it("undated-only renders the heading and the undated list", () => {
    const html = render(
      series([], [undatedLot], { heading: { key: "timeline.onlyUndated", params: { undated: 1 } }, domain_start: null, domain_end: null }),
    );
    expect(html).not.toContain("<svg");
    expect(html).toContain("1 lot n’a pas de dates suivies");
    expect(html).toContain(fr.charts.timeline.undatedTitle);
    expect(html).toContain(`${fr.charts.reasons.missing_dates}, ${fr.charts.riskNotComputed}`);
  });

  it("bar count equals dated rows and table rows equal dated rows plus undated lots", () => {
    const html = render(series([straddling, before, after, expired, failed], [undatedLot]));
    expect(count(html, /class="tl-bar"/g)).toBe(5);
    expect(count(html, /<tr data-row=/g)).toBe(6);
    expect(html).toContain('role="img"');
    expect(html).toContain('aria-labelledby="timeline-title"');
    expect(html).toContain("<desc>");
  });

  it("test_every_drawn_number_is_in_the_table", () => {
    for (const locale of ["fr", "ar"] as const) {
      const html = render(series([straddling, expired, failed], [undatedLot]), locale);
      const datums = datumTexts(html);
      expect(datums).toHaveLength(1);
      for (const datum of datums) {
        const cells = rowCellsFromHtml(html, datum.row);
        expect(cells.length).toBeGreaterThan(0);
        expect(cells).toContain(formatNumber(28, locale));
        expect(datum.text).toContain("28");
      }
    }
  });

  it("expired row has the overrun datum and no band", () => {
    const withBand = row("L6", {
      ...expired,
      lot_id: "L6",
      band: straddling.band,
    });
    const html = render(series([withBand]));
    expect(tag(html, "overrun-bar-L6")).toContain('class="tl-overrun"');
    expect(html).toContain('data-testid="overrun-L6"');
    expect(datumTexts(html)).toEqual([{ row: "L6", text: "+28 j" }]);
    expect(html).not.toContain("tl-band");
    expect(html).not.toContain("tl-p50");
  });

  it("test_band_segments_in_three_cases", () => {
    const html = render(series([straddling, before, after]));
    // fully before: one neutral rect
    expect(html).toContain('data-testid="band-before-L2"');
    expect(html).not.toContain('data-testid="band-after-L2"');
    // fully after: one orange-red rect
    expect(html).toContain('data-testid="band-after-L3"');
    expect(html).not.toContain('data-testid="band-before-L3"');
    // straddling: both, meeting at the J120 day boundary
    const beforeEnd = num(html, "band-before-L1", "x") + num(html, "band-before-L1", "width");
    expect(num(html, "band-after-L1", "x")).toBeCloseTo(beforeEnd, 5);
    expect(count(html, /class="tl-band"/g)).toBe(2);
    expect(count(html, /class="tl-band-after"/g)).toBe(2);
    for (const id of ["band-before-L1", "band-after-L1", "band-before-L2", "band-after-L3"]) {
      expect(num(html, id, "width")).toBeGreaterThanOrEqual(0);
    }
  });

  it("the overrun rect lies right of the J120 x in fr and left of it in ar", () => {
    const s = series([expired]);
    const fr1 = render(s, "fr");
    const barFr = num(fr1, "bar-L4", "x") + num(fr1, "bar-L4", "width");
    expect(num(fr1, "overrun-bar-L4", "x")).toBeCloseTo(barFr, 5);
    const ar1 = render(s, "ar");
    expect(num(ar1, "overrun-bar-L4", "x") + num(ar1, "overrun-bar-L4", "width")).toBeCloseTo(num(ar1, "bar-L4", "x"), 5);
    expect(num(ar1, "overrun-bar-L4", "x")).toBeLessThan(num(ar1, "bar-L4", "x"));
  });

  it("in ar an earlier date has a larger x", () => {
    const html = render(series([straddling]), "ar");
    expect(html).toContain('data-dir="rtl"');
    expect(num(html, "bar-L1", "x")).toBeGreaterThan(num(html, "band-before-L1", "x") - 1);
    const frHtml = render(series([straddling]), "fr");
    expect(num(frHtml, "band-after-L1", "x")).toBeGreaterThan(num(frHtml, "band-before-L1", "x"));
    expect(num(html, "band-after-L1", "x")).toBeLessThan(num(html, "band-before-L1", "x"));
  });

  it("test_simulated_label_in_both_locales", () => {
    for (const locale of ["fr", "ar"] as const) {
      const html = render(series([straddling]), locale);
      const label = catalogues[locale].charts.simulated;
      expect(html).toContain(`<li class="tl-simulated">${label}</li>`);
      expect(html).toContain(`${catalogues[locale].charts.timeline.columns.p10} (${label})`);
      expect(html).toContain("42");
    }
  });

  it("restricted shows the notice and no band, percentile or risk column", () => {
    const html = render(series([straddling, expired]), "fr", "restricted", null);
    expect(html).toContain(fr.charts.restricted);
    expect(html).not.toContain("tl-band");
    expect(html).not.toContain("tl-p50");
    expect(html).not.toContain("tl-simulated");
    expect(html).not.toContain(fr.charts.timeline.columns.p10);
    expect(html).not.toContain(fr.charts.timeline.columns.risk);
    expect(count(html, /<th scope="col">/g)).toBe(6);
    expect(count(html, /class="tl-bar"/g)).toBe(2);
  });

  it("the today line stays inside the SVG when every opening is in the future", () => {
    const future = row("L7", { opening: "2027-02-01", j120: "2027-06-02", days_left: 187 });
    for (const locale of ["fr", "ar"] as const) {
      const html = render(series([future], [], { domain_start: "2027-02-01", domain_end: "2027-06-02" }), locale);
      const x = num(html, "timeline-today", "x1");
      expect(x).toBeGreaterThanOrEqual(0);
      expect(x).toBeLessThanOrEqual(800);
    }
  });
});
