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
const COMPOSER = 'name="text"';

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

describe("the free-text composer", () => {
  it("test_composer_takes_free_text_at_governorate_and_zone", () => {
    for (const step of ["governorate", "zone"] as const) {
      const html = render(reply({ step }));
      expect(html).toContain(COMPOSER);
      expect(html).toContain('maxLength="500"');
      expect(html).toContain(fr.dalila.conversation.composerLabel);
    }
  });

  it("test_area_step_keeps_one_text_field_with_the_area_example", () => {
    const html = render(reply({ step: "area" }));
    expect(html).toContain(fr.dalila.conversation.areaPlaceholder);
    expect(html).toContain(fr.dalila.conversation.areaNote);
    expect(html.match(/name="text"/g)).toHaveLength(1);
  });

  it("test_composer_stays_open_at_ranked_and_done", () => {
    for (const step of ["ranked", "done"] as const) {
      const html = render(reply({ step, ranked: [LOT] }));
      expect(html).toContain(COMPOSER);
      expect(html).toContain("Zone Exemple");
    }
  });

  it("test_choice_buttons_and_the_composer_are_both_offered_at_a_question", () => {
    const html = render(reply({ step: "governorate" }));
    expect(html).toContain('value="gov:1"');
    expect(html).toContain(COMPOSER);
  });
});
