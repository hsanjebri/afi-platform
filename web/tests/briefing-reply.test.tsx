import { createTranslator } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { BriefingReply } from "@/components/rassed/briefing-reply";
import type { AppLocale } from "@/i18n/routing";
import { replyView, type BriefingReply as Reply } from "@/lib/briefing";
import { intlLocale } from "@/lib/format";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const catalogues = { fr, ar } as const;

function translator(locale: AppLocale) {
  return createTranslator({
    locale: intlLocale(locale),
    messages: catalogues[locale].briefing as never,
  }) as unknown as (key: string, values?: Record<string, number | string>) => string;
}

function render(locale: AppLocale, reply: Reply): string {
  const view = replyView(reply);
  const body = renderToStaticMarkup(<BriefingReply view={view} t={translator(locale)} locale={locale} />);
  return locale === "ar" ? `<div dir="rtl">${body}</div>` : body;
}

const code: Reply = {
  text: "Deux lots.\n• AO 1, lot 1 : risque 60 % (simulé)\n• AO 2, lot 1 : risque 100 % (constaté)",
  outcome: "code_answer",
  language: "fr",
  route: "at_risk",
  model_written: false,
};

describe("BriefingReply", () => {
  it("renders French lines in order, keeping (simulé) verbatim", () => {
    const html = render("fr", code);
    expect(html).toContain("risque 60 % (simulé)");
    expect(html).toContain("risque 100 % (constaté)");
    expect(html.indexOf("Deux lots.")).toBeLessThan(html.indexOf("AO 1, lot 1"));
    expect(html.indexOf("AO 1, lot 1")).toBeLessThan(html.indexOf("AO 2, lot 1"));
    expect(html.match(/<li /g)).toHaveLength(2);
    expect(html).toContain("<ul>");
    expect(html).toContain("Réponse établie par le code");
    expect(html).not.toContain('role="alert"');
  });

  it("names the model in the caption when it wrote the reply", () => {
    const html = render("fr", { ...code, outcome: "answered", model_written: true });
    expect(html).toContain("Rédigé par le modèle, chiffres vérifiés par le code");
  });

  it("renders Arabic with Arabic captions inside a right-to-left wrapper", () => {
    const html = render("ar", { ...code, language: "ar" });
    expect(html.startsWith('<div dir="rtl">')).toBe(true);
    expect(html).toContain(ar.briefing.caption.code);
    expect(/[؀-ۿ]/.test(ar.briefing.caption.code)).toBe(true);
    expect(html).toContain('lang="ar"');
    expect(html).toContain("(simulé)");
  });

  it("renders the unavailable panel with role alert and the reply text", () => {
    const html = render("fr", { ...code, outcome: "tool_failed", text: "Calcul impossible" });
    expect(html).toContain('role="alert"');
    expect(html).toContain(fr.briefing.unavailableTitle);
    expect(html).toContain(fr.briefing.unavailableBody);
    expect(html).toContain("Calcul impossible");
    expect(html).not.toContain("<ul>");
  });

  it("renders the unavailable panel without text for an empty reply", () => {
    const html = render("ar", { ...code, text: "" });
    expect(html).toContain('role="alert"');
    expect(html).toContain(ar.briefing.unavailableTitle);
  });

  it("renders a note without an alert", () => {
    const html = render("fr", { ...code, outcome: "needs_input", text: "Précisez le marché" });
    expect(html).toContain("Précisez le marché");
    expect(html).not.toContain('role="alert"');
  });

  it("renders a table with header and rows", () => {
    const tableReply: Reply = {
      text: "Résumé\n§TABLE§\nLot\tRisque\tÉtape\nAO 1\t60%\tSigned\nAO 2\t55%\tOpen",
      outcome: "code_answer",
      language: "fr",
      route: "at_risk",
      model_written: false,
    };
    const html = render("fr", tableReply);
    expect(html).toContain("<table");
    expect(html).toContain("<thead>");
    expect(html).toContain("<tbody>");
    expect(html).toContain("Lot");
    expect(html).toContain("Risque");
    expect(html).toContain("Étape");
    expect(html).toContain("AO 1");
    expect(html).toContain("60%");
    expect(html).toContain("Signed");
    expect(html.match(/<tr>/g)).toHaveLength(3); // 1 header + 2 body rows
    expect(html).toContain("Réponse établie par le code");
  });

  it("renders table with data-testid for testing", () => {
    const tableReply: Reply = {
      text: "§TABLE§\nCol\tVal\nA\t1",
      outcome: "code_answer",
      language: "fr",
      route: "at_risk",
      model_written: false,
    };
    const html = render("fr", tableReply);
    expect(html).toContain('data-testid="briefing-table"');
  });

  it("renders mixed content with table and bullets", () => {
    const mixedReply: Reply = {
      text: "Summary\n§TABLE§\nCol1\tCol2\nVal1\tVal2\n\n• Item 1\n• Item 2",
      outcome: "code_answer",
      language: "fr",
      route: "at_risk",
      model_written: false,
    };
    const html = render("fr", mixedReply);
    expect(html).toContain("<table");
    expect(html).toContain("<ul>");
    expect(html).toContain("Item 1");
    expect(html).toContain("Item 2");
    // Verify the structure has paragraph, table, and list items
    expect(html).toContain("Summary");
    expect(html.match(/<tr>/g)).toHaveLength(2); // 1 header + 1 data row
  });
});
