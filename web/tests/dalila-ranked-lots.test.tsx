import { createTranslator } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { RankedLots } from "@/components/dalila/ranked-lots";
import { TagChips } from "@/components/dalila/tag-chip";
import type { Outcome, RankedLot, Tag } from "@/lib/dalila-conversation";
import { intlLocale } from "@/lib/format";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

type TestLocale = "fr" | "ar";

const catalogues = { fr, ar } as const;

function translator(locale: TestLocale) {
  return createTranslator({
    locale: intlLocale(locale),
    messages: catalogues[locale].dalila.conversation as never,
  }) as unknown as (key: string, values?: Record<string, number | string>) => string;
}

const LOT = (rank: number, lotId: number, area: number | null = 5000): RankedLot => ({
  rank,
  lot_id: lotId,
  zone_code: 1,
  zone_name_fr: "Zone du port",
  zone_name_ar: "منطقة الميناء",
  area,
  score: "0.40000",
  max_score: "1.0",
});

const THREE = [LOT(1, 1002), LOT(2, 1004), LOT(3, 1003)];

function render(locale: TestLocale, parts: { ranked?: RankedLot[]; candidates?: number | null; tags?: Tag[]; outcome?: Outcome }) {
  const t = translator(locale);
  const body = renderToStaticMarkup(
    <div>
      {parts.tags && <TagChips tags={parts.tags} t={t} />}
      {parts.ranked && <RankedLots ranked={parts.ranked} candidates={parts.candidates ?? null} outcome={parts.outcome ?? "ranked"} t={t} locale={locale} />}
    </div>,
  );
  return locale === "ar" ? `<div dir="rtl">${body}</div>` : body;
}

describe("RankedLots", () => {
  it("renders exactly one card per ranked lot", () => {
    const html = render("fr", { ranked: THREE, candidates: 4 });
    expect(html.match(/class="ranked-card"/g)).toHaveLength(3);
    for (const lot of THREE) expect(html).toContain(`data-lot="${lot.lot_id}"`);
  });

  it("shows the honest count of candidates, not the number of cards", () => {
    const html = render("fr", { ranked: THREE, candidates: 4 });
    expect(html).toContain("4 lots correspondent");
    expect(html.match(/class="ranked-card"/g)).toHaveLength(3);
  });

  it("says two lots for a two-lot zone, without padding", () => {
    const html = render("fr", { ranked: THREE.slice(0, 2), candidates: 2 });
    expect(html.match(/class="ranked-card"/g)).toHaveLength(2);
    expect(html).toContain("2 lots correspondent");
    expect(html).toContain(fr.dalila.conversation.rankedTitle);
  });

  it("says nothing matches for an empty ranking", () => {
    const html = render("fr", { ranked: [], candidates: 0, outcome: "none_found" });
    expect(html).toContain(fr.dalila.conversation.none);
    expect(html).not.toContain("ranked-card");
  });

  it.each<Outcome>(["question", "restate", "ranked", "fewer_than_three"])(
    "does not say nothing matches for an empty ranking while the outcome is %s",
    (outcome) => {
      const html = render("fr", { ranked: [], candidates: null, outcome });
      expect(html).not.toContain(fr.dalila.conversation.none);
      expect(html).not.toContain("dalila-no-lot");
    },
  );

  it("says that only the first lots are ranked when more match than are shown", () => {
    const html = render("fr", { ranked: THREE, candidates: 8 });
    expect(html).toContain("8 lots correspondent à votre demande ; les 3 premiers sont classés ci-dessous.");
    expect(html.match(/class="ranked-card"/g)).toHaveLength(3);
  });

  it("uses the plain count when every match is shown", () => {
    const html = render("fr", { ranked: THREE, candidates: 3 });
    expect(html).toContain("3 lots correspondent");
    expect(html).not.toContain("premiers");
  });

  it("shows the recorded zone name in the visitor's language", () => {
    expect(render("fr", { ranked: THREE, candidates: 3 })).toContain("Zone du port");
    expect(render("ar", { ranked: THREE, candidates: 3 })).toContain("منطقة الميناء");
  });

  it("puts the rank and the lot label in the head of each card, the rest below it", () => {
    const html = render("fr", { ranked: THREE, candidates: 3 });
    const cards = html.split('class="ranked-card"').slice(1);
    expect(cards).toHaveLength(3);
    cards.forEach((card, i) => {
      const head = /<div class="ranked-card-head"[^>]*>(.*?)<\/div>/s.exec(card)?.[1] ?? "";
      expect(head).toContain(`Rang ${i + 1}`);
      expect(head).toContain(`Lot ${THREE[i].lot_id}`);
      expect(head).toMatch(/<h4 class="ranked-lot">/);
      expect(head).not.toContain("Zone du port");
      expect(card.slice(card.indexOf("</div>"))).toContain("Zone du port");
    });
  });

  it("shows no price anywhere", () => {
    const html = render("fr", { ranked: THREE, candidates: 4 });
    expect(html.toLowerCase()).not.toContain("prix");
    expect(html.toLowerCase()).not.toContain("price");
    expect(html).not.toContain("DT");
  });

  it("renders the Arabic copy inside a right-to-left wrapper", () => {
    const html = render("ar", { ranked: THREE, candidates: 4, tags: [{ kind: "PDF", ref: 1002 }] });
    expect(html.startsWith('<div dir="rtl">')).toBe(true);
    expect(html).toContain(ar.dalila.conversation.candidatesTop.replace("{n}", "4").replace("{shown}", "3"));
  });
});

describe("TagChips", () => {
  it("draws one chip per tag, the zone first", () => {
    const tags: Tag[] = [
      { kind: "ZONE", ref: 1 },
      { kind: "LOT", ref: 1002 },
      { kind: "PDF", ref: 1002 },
    ];
    const html = render("fr", { tags });
    expect(html.match(/class="tag-chip pv-chip"/g)).toHaveLength(3);
    expect(html.indexOf("ZONE")).toBeLessThan(html.indexOf("LOT"));
  });

  it("disables the PDF chip and says it comes soon", () => {
    const html = render("fr", { tags: [{ kind: "PDF", ref: 1002 }] });
    expect(html).toContain('aria-disabled="true"');
    expect(html).toContain(fr.dalila.conversation.pdfSoon);
    expect(html).toContain("1002");
  });

  it("leaves the zone and lot chips enabled", () => {
    const html = render("fr", { tags: [{ kind: "ZONE", ref: 1 }] });
    expect(html).not.toContain("aria-disabled");
  });
});
