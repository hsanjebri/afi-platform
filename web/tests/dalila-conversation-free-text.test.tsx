import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/app/[locale]/(dalila)/dalila/actions", () => ({
  converse: vi.fn(),
  resume: vi.fn(),
}));

import { Conversation } from "@/components/dalila/conversation";
import type { RankedLot, Reply } from "@/lib/dalila-conversation";
import { intlLocale } from "@/lib/format";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const catalogues = { fr, ar } as const;
const KEPT = "0123456789abcdef0123456789abcdef";
const LABELS = { fr: "Choix", ar: "خيار", en: "Choice", de: "Wahl", tr: "Seçim" };

const LOT: RankedLot = {
  rank: 1,
  lot_id: 9001,
  lot_number: "Z9",
  zone_code: 4,
  zone_name_fr: "Zone Exemple",
  zone_name_ar: null,
  area: 5000,
  score: "3.5",
  max_score: "5",
};

function reply(over: Partial<Reply> = {}): Reply {
  return {
    conversation_id: KEPT,
    step: "governorate",
    text: "Quel gouvernorat ?",
    language: "fr",
    tags: [],
    choices: [{ key: "gov:1", labels: LABELS, value: 1 }],
    ranked: [],
    candidates: null,
    outcome: "question",
    model_written: false,
    grounding_problems: [],
    simulated: false,
    ...over,
  };
}

function render(initialReply: Reply, locale: "fr" | "ar" = "fr"): string {
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={intlLocale(locale)} messages={catalogues[locale] as never}>
      <Conversation locale={locale} initialReply={initialReply} />
    </NextIntlClientProvider>,
  );
}

const AREA_LINE = "dalila-requested-area";
const FREE = 'data-testid="dalila-free-text"';

beforeEach(() => vi.clearAllMocks());

describe("the area line", () => {
  it("test_requested_area_shown_before_ranked_lots", () => {
    const html = render(reply({ step: "ranked", outcome: "ranked", ranked: [LOT], requested_area: 5000 }));
    expect(html).toContain("Surface demandée : 5000");
    expect(html.indexOf(AREA_LINE)).toBeGreaterThan(-1);
    expect(html.indexOf(AREA_LINE)).toBeLessThan(html.indexOf("Zone Exemple"));
  });

  it("test_requested_area_shown_while_pending", () => {
    const html = render(reply({ step: "zone", requested_area: 3000 }));
    expect(html).toContain("Surface demandée : 3000");
  });

  it("test_no_area_line_without_area", () => {
    for (const value of [null, undefined, 0, 1.5]) {
      const html = render(reply({ requested_area: value }));
      expect(html).not.toContain(AREA_LINE);
    }
  });

  it("test_arabic_area_line", () => {
    const html = render(reply({ language: "ar", requested_area: 5000 }), "ar");
    expect(html).toContain("المساحة المطلوبة: 5000");
  });
});

describe("the free-text field", () => {
  it("test_free_text_field_at_governorate_and_zone", () => {
    for (const step of ["governorate", "zone"] as const) {
      const html = render(reply({ step }));
      expect(html).toContain(FREE);
      expect(html).toContain(fr.dalila.conversation.freeTextLabel);
      expect(html).toContain('name="text"');
      expect(html).toContain('maxLength="500"');
    }
  });

  it("test_area_step_keeps_area_field", () => {
    const html = render(reply({ step: "area" }));
    expect(html).toContain(fr.dalila.conversation.areaLabel);
    expect(html).not.toContain(FREE);
    expect(html.match(/name="text"/g)).toHaveLength(1);
  });

  it("test_no_text_field_at_ranked_and_done", () => {
    for (const step of ["ranked", "done"] as const) {
      const html = render(reply({ step, ranked: [LOT] }));
      expect(html).not.toContain(FREE);
      expect(html).not.toContain('name="text"');
    }
  });

  it("test_free_text_field_precedes_choice_buttons", () => {
    const html = render(reply({ step: "governorate" }));
    expect(html.indexOf(FREE)).toBeGreaterThan(-1);
    expect(html.indexOf(FREE)).toBeLessThan(html.indexOf('value="gov:1"'));
  });
});
