import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { rowCellsFromHtml } from "@/components/rassed/data-table";
import { ZoneMap } from "@/components/rassed/zone-map";
import type { AppLocale } from "@/i18n/routing";
import fr from "@/messages/fr.json";
import type { ZoneMapData } from "@/lib/rassed-phase-two";

import { charts } from "./phase-two-fixture";
import { translatorFor } from "./phase-two-render";

const render = (map: ZoneMapData, locale: AppLocale = "fr") =>
  renderToStaticMarkup(<ZoneMap map={map} locale={locale} t={translatorFor(locale)} />);

const map = () => charts().zones;
const column = (html: string, governorate: string) =>
  Number(new RegExp(`data-governorate="${governorate}"[^>]*grid-column:(\\d+)`).exec(html)![1]);

describe("zone map", () => {
  it("test_placed_governorates_show_their_counts_and_unknown_ones_stay_listed", () => {
    const html = render(map());
    expect(html).toContain('data-governorate="بنزرت" data-lots="5" data-signed="2"');
    expect(html).toContain('data-governorate="تونس" data-lots="2" data-signed="0"');
    // the entry with no governorate is listed, with its own counts, not dropped and not added to another
    const unplaced = /data-testid="zones-unplaced"[\s\S]*?<\/section>/.exec(html)![0];
    expect(unplaced).toContain(fr.charts.phaseTwo.zones.noGovernorate);
    expect(unplaced).toContain("0/1");
  });

  it("test_badge_says_tracking_data_with_proposed_and_validated_never_simule", () => {
    const html = render(map());
    expect(html).toContain("données de suivi AFI · zones proposées : 4 / validées : 3");
    expect(html).not.toContain("simulé");
    expect(html).not.toContain(fr.charts.phaseTwo.filtersNotApplied);
  });

  it("test_unlocated_lots_are_counted_in_a_note", () => {
    expect(render(map())).toContain("4 lots sans localisation");
    expect(render({ ...map(), unlocated: 0 })).not.toContain("sans localisation");
  });

  it("test_rtl_mirrors_the_columns", () => {
    const ltr = render(map(), "fr");
    const rtl = render(map(), "ar");
    expect(column(ltr, "بنزرت") + column(rtl, "بنزرت")).toBe(7); // 6 columns: col 4 <-> col 3
    expect(column(ltr, "بنزرت")).not.toBe(column(rtl, "بنزرت"));
    expect(rtl).toContain('data-dir="rtl"');
  });

  it("test_data_table_has_one_row_per_zone_and_matches_the_tiles", () => {
    const html = render(map());
    expect(html.match(/<tr data-row=/g)).toHaveLength(3);
    expect(rowCellsFromHtml(html, "بنزرت|Z1")).toEqual(["بنزرت", "Z1", "5", "2", "2", "1", "0", "3", "2"]);
    expect(rowCellsFromHtml(html, "تونس|unset")[1]).toBe(fr.charts.phaseTwo.zones.unsetZone);
  });

  it("test_empty_map_keeps_heading_and_the_unlocated_note", () => {
    const html = render({ ...map(), governorates: [], validated: 0, proposed: 0, heading: { key: "zones.empty", params: {} } });
    expect(html).not.toContain("tile-grid");
    expect(html).toContain(fr.charts.headings.zones.empty);
    expect(html).toContain("4 lots sans localisation");
  });
});
