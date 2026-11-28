import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/app/[locale]/(rassed)/rassed/briefing/actions", () => ({
  ask: vi.fn(),
  prepareSynthesis: vi.fn(),
}));

import { BriefingForm } from "@/app/[locale]/(rassed)/rassed/briefing/briefing-form";
import type { AskState, SynthesisState } from "@/app/[locale]/(rassed)/rassed/briefing/actions";
import type { AppLocale } from "@/i18n/routing";
import { intlLocale } from "@/lib/format";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const catalogues = { fr, ar } as const;

function render(
  locale: AppLocale,
  props: { canPrepare?: boolean; canReadRisk?: boolean; initialAsk?: AskState; initialSynthesis?: SynthesisState } = {},
): string {
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={intlLocale(locale)} messages={catalogues[locale] as never}>
      <BriefingForm locale={locale} canPrepare={props.canPrepare ?? true} canReadRisk={props.canReadRisk ?? true} {...props} />
    </NextIntlClientProvider>,
  );
}

const answer: AskState = {
  view: { kind: "answer", caption: "code", blocks: [{ type: "paragraph", text: "Deux lots." }] },
  error: null,
  question: "",
};
const unavailable: AskState = { view: { kind: "unavailable", text: "" }, error: null, question: "" };
const draft: SynthesisState = {
  draft: { id: 7, kind: "dg_synthesis", title: "Synthèse test", label: "projet à valider", status: "pending" },
  error: null,
};

describe("BriefingForm", () => {
  it.each(["fr", "ar"] as const)("the hidden locale input carries %s", (locale) => {
    expect(render(locale)).toContain(`<input type="hidden" name="locale" value="${locale}"/>`);
  });

  it("a prepared draft shows the label, the not-sent note and the download link", () => {
    const html = render("fr", { initialAsk: answer, initialSynthesis: draft });
    expect(html).toContain(">projet à valider</span>");
    expect(html).toContain(fr.briefing.synthesis.notSent);
    expect(html).toContain("/api/drafts/7/document");
    const htmlAr = render("ar", { initialAsk: answer, initialSynthesis: draft });
    expect(htmlAr).toContain(ar.briefing.synthesis.label);
    expect(htmlAr).toContain(ar.briefing.synthesis.notSent);
  });

  it("an unavailable reply shows the unavailable panel and no synthesis button", () => {
    const html = render("fr", { initialAsk: unavailable });
    expect(html).toContain('data-testid="briefing-unavailable"');
    expect(html).not.toContain(fr.briefing.synthesis.prepare);
  });

  it("an answer shows the synthesis button only to roles that may prepare it", () => {
    expect(render("fr", { initialAsk: answer })).toContain(fr.briefing.synthesis.prepare);
    expect(render("fr", { initialAsk: answer, canPrepare: false })).not.toContain(fr.briefing.synthesis.prepare);
  });

  it("the form error is an alert", () => {
    const html = render("fr", { initialAsk: { view: null, error: "invalid", question: "q" } });
    expect(html).toContain(`<p class="ack-error" role="alert">${fr.briefing.errors.invalid}</p>`);
  });

  it("a synthesis error is an alert", () => {
    const html = render("fr", { initialAsk: answer, initialSynthesis: { draft: null, error: "noData" } });
    expect(html).toContain(`role="alert">${fr.briefing.synthesis.noData}</p>`);
  });
});

describe("BriefingForm risk gate (#162)", () => {
  it.each(["fr", "ar"] as const)("a reader of risk gets the four suggestions and no note in %s", (locale) => {
    const html = render(locale, { canReadRisk: true });
    expect([...html.matchAll(/class="brief-card"/g)]).toHaveLength(4);
    expect(html).toContain(catalogues[locale].briefing.suggestions.critical);
    expect(html).toContain(catalogues[locale].briefing.suggestions.save);
    expect(html).not.toContain(catalogues[locale].briefing.riskReserved);
  });

  it.each(["fr", "ar"] as const)("another role gets only alerts and portfolio, and the note, in %s", (locale) => {
    const html = render(locale, { canReadRisk: false });
    expect([...html.matchAll(/class="brief-card"/g)]).toHaveLength(2);
    expect(html).toContain('value="alerts"');
    expect(html).toContain('value="portfolio"');
    expect(html).not.toContain('value="at_risk"');
    expect(html).not.toContain('value="save_all"');
    expect(html).not.toContain(catalogues[locale].briefing.suggestions.critical);
    expect(html).not.toContain(catalogues[locale].briefing.suggestions.save);
    expect(html).toContain(catalogues[locale].briefing.riskReserved);
  });
});
