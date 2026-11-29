import { createTranslator } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { MapLegend } from "@/components/dalila/map-legend";
import { MapRankedList } from "@/components/dalila/map-ranked-list";
import type { DrawStatus, LegendEntry, LotRow, NotOnMapReason, RankRow } from "@/lib/dalila-map-types";
import { intlLocale } from "@/lib/format";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

type TestLocale = "fr" | "ar";
const catalogues = { fr, ar } as const;

function translator(locale: TestLocale) {
  return createTranslator({
    locale: intlLocale(locale),
    messages: catalogues[locale].dalila.map as never,
  }) as unknown as (key: string, values?: Record<string, number | string>) => string;
}

const STATUSES: DrawStatus[] = ["ok", "invalid", "missing", "unparsable", "out_of_range"];
const REASONS: NotOnMapReason[] = ["no_zone", "zone_unavailable", "not_in_zone", "no_position", "loading"];

const LEGEND: LegendEntry[] = [
  { styleClass: "c0", code: 3, count: 1 },
  { styleClass: "c1", code: 7, count: 2 },
  { styleClass: "other", code: null, count: 4 },
  { styleClass: "none", code: null, count: 0 },
];

function row(lotId: number, status: DrawStatus, over: Partial<LotRow> = {}): LotRow {
  return {
    lot_id: lotId, lot_number: `N${lotId}`, zone_code: 9, zone_name: "Zone test", state_code: 3,
    styleClass: "c0", status, rank: null, ...over,
  };
}

function legend(locale: TestLocale, over: Partial<Parameters<typeof MapLegend>[0]> = {}) {
  return renderToStaticMarkup(
    <MapLegend
      legend={LEGEND} lotRows={[]} zonesNotPlaced={0} hasApproximate={false} hasRanked={false}
      t={translator(locale)} {...over}
    />,
  );
}

const RANKED = (rank: number, lotId: number, over: Partial<RankRow> = {}): RankRow => ({
  rank, lot_id: lotId, zone_code: 9, zone_name: "Zone test", placed: true, approximate: false, reason: null, ...over,
});

describe("MapLegend", () => {
  it("test_state_code_shown_raw_with_undocumented_note", () => {
    const html = legend("fr");
    expect(html).toContain("Code d’état 3");
    expect(html).toContain("Code d’état 7");
    expect(html).toContain(fr.dalila.map.legendNote);
  });

  it("test_every_entry_has_text_label", () => {
    const html = legend("fr", { hasApproximate: true, hasRanked: true });
    const swatches = html.match(/<span class="dalila-legend-swatch[^"]*"[^>]*><\/span>/g) ?? [];
    expect(swatches.length).toBe(LEGEND.length + 3);
    for (const s of swatches) expect(s).toContain('aria-hidden="true"');
    const pairs = html.match(/<span class="dalila-legend-swatch[^"]*"[^>]*><\/span><span>[^<]+<\/span>/g) ?? [];
    expect(pairs.length).toBe(swatches.length);
  });

  it("test_other_and_none_labels", () => {
    const html = legend("fr");
    expect(html).toContain("Autres codes d’état");
    expect(html).toContain("Sans code d’état");
  });

  it("test_counts_use_plural", () => {
    const fr1 = legend("fr", { zonesNotPlaced: 1 });
    expect(fr1).toContain("1 lot<");
    expect(fr1).toContain("2 lots<");
    expect(fr1).toContain("1 zone sans position");
    expect(legend("fr", { zonesNotPlaced: 3 })).toContain("3 zones sans position");
    expect(legend("fr")).not.toContain("zone sans position");
    const ar0 = legend("ar");
    expect(ar0).toContain("قطعة واحدة");
    expect(ar0).toContain("لا توجد قطعة");
  });

  it("test_not_drawn_count_and_table_rows", () => {
    const rows = STATUSES.map((s, i) => row(i + 1, s, { rank: s === "ok" ? 2 : null, state_code: s === "ok" ? 3 : null }));
    const html = legend("fr", { lotRows: rows });
    expect(html).toContain("4 lots sans tracé sur la carte");
    expect(html).toContain('<details class="dalila-map-data">');
    expect(html).toMatch(/<\/summary><div class="dalila-map-data-scroll"><table>.*<\/table><\/div><\/details>/);
    for (const [i, s] of STATUSES.entries()) {
      const tr = html.match(new RegExp(`<tr data-lot="${i + 1}" data-status="${s}">.*?</tr>`))?.[0] ?? "";
      expect(tr).toContain(fr.dalila.map.footprintStatus[s]);
      expect(tr).toContain(`N${i + 1}`);
    }
    expect(html).toContain("<td>2</td>");
    expect(html).toContain("—");
    expect(html).toContain("Sans code d’état</td>");
    const allOk = legend("fr", { lotRows: [row(1, "ok")] });
    expect(allOk).not.toContain("sans tracé sur la carte");
  });

  it("falls back to zone code and lot id", () => {
    const html = legend("fr", { lotRows: [row(41, "ok", { lot_number: null, zone_name: null })] });
    expect(html).toContain("Zone 9");
    expect(html).toContain('<th scope="row">41</th>');
  });

  it("test_arabic_render_has_arabic_labels", () => {
    const rows = STATUSES.map((s, i) => row(i + 1, s, { zone_name: "منطقة", lot_number: null }));
    const html = `<div dir="rtl">${legend("ar", { lotRows: rows, hasApproximate: true, hasRanked: true, zonesNotPlaced: 2 })}</div>`;
    for (const s of STATUSES) expect(html).toContain(ar.dalila.map.footprintStatus[s]);
    expect(html).toContain("رمز الحالة 3");
    expect(html).toContain(ar.dalila.map.dataTitle);
    for (const french of ["Légende", "Code d’état", "Tracé", "Zone ", "Autres codes", "lots"]) {
      expect(html).not.toContain(french);
    }
  });
});

describe("MapRankedList", () => {
  it("test_ranked_list_keeps_given_order", () => {
    const rows = [RANKED(1, 1004), RANKED(2, 1002), RANKED(3, 1003)];
    const html = renderToStaticMarkup(<MapRankedList rows={rows} t={translator("fr")} />);
    const lots = [...html.matchAll(/<li [^>]*data-lot="(\d+)"/g)].map((m) => m[1]);
    expect(lots).toEqual(["1004", "1002", "1003"]);
    expect(html).toContain("Rang 1 : lot 1004");
    expect(html).toContain('data-placed="true"');
  });

  it("test_ranked_list_does_not_reorder_by_rank", () => {
    const rows = [RANKED(3, 1001), RANKED(1, 1002), RANKED(2, 1003)];
    const html = renderToStaticMarkup(<MapRankedList rows={rows} t={translator("fr")} />);
    const items = [...html.matchAll(/<li [^>]*data-rank="(\d+)" data-lot="(\d+)"/g)].map((m) => [m[1], m[2]]);
    expect(items).toEqual([["3", "1001"], ["1", "1002"], ["2", "1003"]]);
    expect(html).toContain("Rang 3 : lot 1001");
    expect(html.indexOf("Rang 3")).toBeLessThan(html.indexOf("Rang 1"));
  });

  it("marks approximate positions", () => {
    const html = renderToStaticMarkup(
      <MapRankedList rows={[RANKED(1, 5, { approximate: true })]} t={translator("fr")} />,
    );
    expect(html).toContain('data-approximate="true"');
    expect(html).toContain(fr.dalila.map.approximate);
    expect(html).not.toContain("))");
    expect(html).toContain(" — ");
  });

  it("test_ranked_list_reasons_translated", () => {
    for (const locale of ["fr", "ar"] as const) {
      for (const reason of REASONS) {
        const html = renderToStaticMarkup(
          <MapRankedList rows={[RANKED(1, 5, { placed: false, zone_code: null, reason })]} t={translator(locale)} />,
        );
        expect(html).toContain(`data-reason="${reason}"`);
        expect(html).toContain('data-placed="false"');
        expect(html).toContain(catalogues[locale].dalila.map.notOnMap[reason]);
      }
    }
  });

  it("test_ranked_list_empty_state", () => {
    const html = renderToStaticMarkup(<MapRankedList rows={[]} t={translator("fr")} />);
    expect(html).toContain(fr.dalila.map.rankedEmpty);
    expect(html).toContain(fr.dalila.map.rankedTitle);
    expect(html).not.toContain("<ol");
  });

  it("renders Arabic without French", () => {
    const html = renderToStaticMarkup(
      <div dir="rtl"><MapRankedList rows={[RANKED(1, 5, { approximate: true })]} t={translator("ar")} /></div>,
    );
    expect(html).toContain("الترتيب 1");
    expect(html).not.toContain("Rang");
  });
});
