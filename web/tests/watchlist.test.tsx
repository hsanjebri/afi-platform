import { createTranslator } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { datumTexts, rowCellsFromHtml } from "@/components/rassed/data-table";
import { Watchlist } from "@/components/rassed/watchlist";
import type { AppLocale } from "@/i18n/routing";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import { dialArc } from "@/lib/chart-scale";
import { formatNumber, intlLocale } from "@/lib/format";
import type { DialMark, RiskAccess, RiskStatus, WatchBand, WatchRow, Watchlist as WatchlistData } from "@/lib/rassed-dashboard";

const catalogues = { fr, ar } as const;

function translator(locale: AppLocale) {
  return createTranslator({
    locale: intlLocale(locale),
    messages: catalogues[locale] as never,
  }) as unknown as (key: string, values?: Record<string, number | string>) => string;
}

function marks(unknownKey?: string): DialMark[] {
  const base: DialMark[] = [
    { key: "j60", date: "2026-02-01", fraction: 0.4959 },
    { key: "j120_minus_45", date: "2026-02-15", fraction: 0.6281 },
    { key: "j90", date: "2026-03-03", fraction: 0.7438 },
    { key: "j120", date: "2026-04-02", fraction: 0.9917 },
  ];
  return base.map((m) => (m.key === unknownKey ? { ...m, date: null, fraction: null } : m));
}

function row(n: number, over: Partial<WatchRow> = {}): WatchRow {
  return {
    lot_id: `lot-${n}`,
    n,
    lot_index: null,
    reference: null,
    status: "open",
    opening: "2025-12-03",
    j120: "2026-04-02",
    days_left: 30,
    overrun_days: 0,
    elapsed_days: 91,
    window_days: 121,
    dial_fraction: 0.7521,
    band: "watch" as WatchBand,
    milestones: marks(),
    next_milestone: { key: "j90", date: "2026-03-03", fraction: 0.7438 },
    risk_status: "computed" as RiskStatus,
    risk: 0.42,
    risk_display: "42 %",
    risk_label: "simulé",
    blocking_step: null,
    ...over,
  };
}

function data(rows: WatchRow[], over: Partial<WatchlistData> = {}): WatchlistData {
  return {
    rows,
    undated: [],
    total: rows.length,
    shown: rows.length,
    heading: { key: "watchlist.count", params: { total: rows.length, shown: rows.length, undated: 0 } },
    ...over,
  };
}

function render(list: WatchlistData, locale: AppLocale = "fr", riskAccess: RiskAccess = "full"): string {
  return renderToStaticMarkup(
    <Watchlist watchlist={list} locale={locale} t={translator(locale)} riskAccess={riskAccess} />,
  );
}

function arcs(html: string, lotId: string): string[] {
  const svg = new RegExp(`<svg[^>]*>(?:(?!</svg>)[\\s\\S])*?data-row="${lotId}"[\\s\\S]*?</svg>`).exec(html);
  const found = [...(svg?.[0] ?? "").matchAll(/<path class="dial-(?:track|arc)" d="([^"]*)"/g)];
  return found.map((m) => m[1]);
}

describe("Watchlist", () => {
  it("test_unknown_checkpoint_has_no_tick_and_a_label", () => {
    const html = render(data([row(1, { milestones: marks("j90") })]));
    expect(html.match(/class="dial-tick"/g)).toHaveLength(3);
    expect(html).not.toContain('data-mark="j90"');
    expect(html).toContain("J90 : inconnu");
    expect(render(data([row(1)])).match(/class="dial-tick"/g)).toHaveLength(4);
  });

  it("test_dial_arc_for_stated_fractions", () => {
    for (const fraction of [0.4959, 0.9917]) {
      const html = render(data([row(1, { dial_fraction: fraction })]));
      const [track, arc] = arcs(html, "lot-1");
      expect(arc).toBe(dialArc(fraction, "ltr", 22, 28, 18));
      expect(arc).not.toBe(track);
    }
    const [, half] = arcs(render(data([row(1, { dial_fraction: 0.4959 })])), "lot-1");
    const [, near] = arcs(render(data([row(1, { dial_fraction: 0.9917 })])), "lot-1");
    expect(half).not.toBe(near);
  });

  it("test_dial_mirrors_in_arabic", () => {
    const list = data([row(1, { dial_fraction: 0.9917 })]);
    const fr1 = arcs(render(list, "fr"), "lot-1")[1];
    const ar1 = arcs(render(list, "ar"), "lot-1")[1];
    expect(ar1).toBe(dialArc(0.9917, "rtl", 22, 28, 18));
    expect(ar1).not.toBe(fr1);
    expect(render(list, "ar")).toContain('dir="rtl"');
  });

  it("shows 12 rows of 13 with the footer", () => {
    const rows = Array.from({ length: 12 }, (_, i) => row(i + 1));
    const html = render(data(rows, { total: 13 }));
    expect(html.match(/<li class="watch-row/g)).toHaveLength(12);
    expect(html).toContain("12 sur 13");
  });

  it("lists undated lots with their reason", () => {
    const html = render(
      data([row(1)], {
        undated: [{ lot_id: "u-1", n: 9, lot_index: 2, reference: null, status: "open", reason: "missing_dates" }],
      }),
    );
    expect(html).toContain("9-2: dates manquantes");
    expect(rowCellsFromHtml(html, "u-1")).toContain("dates manquantes");
  });

  it("test_every_drawn_number_is_in_the_table", () => {
    const rows = [
      row(1),
      row(2, { band: "expired", days_left: 0, overrun_days: 5, risk_status: "expired", risk: null, risk_display: null }),
    ];
    for (const locale of ["fr", "ar"] as const) {
      const html = render(data(rows), locale);
      const datums = datumTexts(html);
      expect(datums).toHaveLength(2);
      for (const { row: key, text } of datums) {
        expect(rowCellsFromHtml(html, key)).toContain(text);
      }
      expect(datums[0].text).toBe(formatNumber(30, locale));
      expect(datums[1].text).toBe(formatNumber(5, locale));
    }
  });

  it("shows the simulated label for a computed risk and the reason otherwise", () => {
    const html = render(
      data([row(1), row(2, { risk_status: "simulation_failed", risk: null, risk_display: null })]),
    );
    expect(html).toContain("42 % (simulé)");
    expect(html).toContain("risque non calculé, simulation en échec");
  });

  it("labels an expired row risk as simulated and shows nothing when it is null", () => {
    const expired = { band: "expired" as WatchBand, risk_status: "expired" as RiskStatus, risk: 1 };
    for (const locale of ["fr", "ar"] as const) {
      const html = render(data([row(1, { ...expired, risk_display: "100 %" })]), locale);
      const label = catalogues[locale].charts.simulated;
      expect(html).toContain(`<span class="watch-risk">100 % (${label})</span>`);
      expect(rowCellsFromHtml(html, "lot-1")[6]).toBe(`100 % (${label})`);
      const none = render(data([row(1, { ...expired, risk: null, risk_display: null })]), locale);
      expect(none).not.toContain("watch-risk");
      expect(rowCellsFromHtml(none, "lot-1")[6]).toBe("");
    }
  });

  it("restricted rows show no risk", () => {
    const html = render(
      data([row(1, { risk_status: "restricted", risk: null, risk_display: null, risk_label: null })]),
    );
    expect(html).toContain("Réservé aux rôles de planification");
    expect(html).not.toContain("watch-risk");
    expect(html).not.toContain("simulé");
    expect(rowCellsFromHtml(html, "lot-1")[6]).toBe("");
  });

  it("shows the unknown band as text", () => {
    const html = render(data([row(1, { band: "unknown" })]));
    expect(html).toContain('<span class="watch-band">inconnu</span>');
  });

  it("shows the blocking step next to the risk and in the table", () => {
    const list = data([row(1, { blocking_step: "evaluation_report" })]);
    const frHtml = render(list, "fr");
    expect(frHtml).toContain('<span class="watch-step">Étape bloquante : évaluation des offres</span>');
    expect(rowCellsFromHtml(frHtml, "lot-1")[7]).toBe("Étape bloquante : évaluation des offres");
    const arHtml = render(list, "ar");
    expect(arHtml).toContain('<span class="watch-step">المرحلة المعطلة : تقييم العروض</span>');
    expect(rowCellsFromHtml(arHtml, "lot-1")[7]).toBe("المرحلة المعطلة : تقييم العروض");
  });

  it("shows no blocking line for a computed row without a step", () => {
    const html = render(data([row(1)]));
    expect(html).not.toContain("watch-step");
    expect(rowCellsFromHtml(html, "lot-1")[7]).toBe("");
  });

  it("says offers expired on an expired row in full access", () => {
    const expired = row(1, { band: "expired", risk_status: "expired", risk: 1, risk_display: "100 %" });
    const html = render(data([expired]));
    expect(html).toContain('<span class="watch-step">Offres expirées, contrat non signé</span>');
  });

  it("shows no blocking line to a restricted reader", () => {
    const restricted = row(1, { risk_status: "restricted", risk: null, risk_display: null, risk_label: null });
    const expired = row(2, { band: "expired", risk_status: "expired", risk: null, risk_display: null });
    const html = render(data([restricted, expired]), "fr", "restricted");
    expect(html).not.toContain("watch-step");
    expect(html).not.toContain("Étape bloquante :");
    expect(html).not.toContain("Offres expirées");
    expect(rowCellsFromHtml(html, "lot-1")[7]).toBe("");
    expect(rowCellsFromHtml(html, "lot-2")[7]).toBe("");
  });
});
