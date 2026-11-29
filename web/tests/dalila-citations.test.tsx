import { NextIntlClientProvider, useTranslations } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { Citations } from "@/components/dalila/citations";
import type { Citation } from "@/lib/dalila-conversation";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const KINDS = ["legal", "contractual", "internal", "recommendation"] as const;
const CITATION: Citation = {
  document: "Décret 2024-12 article 7",
  page: 12,
  quote: "Le plafond est fixé",
  rule_kind: "legal",
  version: "v3",
  stale: false,
};

function Screen({ citations }: { citations: Citation[] }) {
  const t = useTranslations("dalila.conversation") as unknown as (k: string, v?: Record<string, string | number>) => string;
  return <Citations citations={citations} t={t} />;
}

function render(locale: "fr" | "ar", citations: Citation[]): string {
  const messages = locale === "fr" ? fr : ar;
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={messages as never}>
      <Screen citations={citations} />
    </NextIntlClientProvider>,
  );
}

describe("the citations of an answer", () => {
  it("shows the document, page, version, quote and the rule type as the API gave them", () => {
    const html = render("fr", [CITATION]);
    expect(html).toContain("Décret 2024-12 article 7");
    expect(html).toContain("page 12");
    expect(html).toContain("version v3");
    expect(html).toContain("Le plafond est fixé");
    expect(html).toContain(fr.dalila.conversation.ruleKinds.legal);
  });

  it("shows nothing when there is no citation", () => {
    expect(render("fr", [])).toBe("");
  });

  it("flags a stale source", () => {
    expect(render("fr", [{ ...CITATION, stale: true }])).toContain(fr.dalila.conversation.citationStale);
  });

  it("has a label for every rule kind in French and Arabic", () => {
    for (const kind of KINDS) {
      expect(fr.dalila.conversation.ruleKinds[kind]).toBeTruthy();
      expect(ar.dalila.conversation.ruleKinds[kind]).toBeTruthy();
    }
    expect(Object.keys(ar.dalila.conversation).sort()).toEqual(Object.keys(fr.dalila.conversation).sort());
  });

  it("renders in Arabic", () => {
    expect(render("ar", [{ ...CITATION, rule_kind: "internal" }])).toContain(ar.dalila.conversation.ruleKinds.internal);
  });
});
