import { renderToStaticMarkup } from "react-dom/server";
import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";
import { InsightsChannel } from "@/components/dalila/insights-channel";
import { InsightsIncentives } from "@/components/dalila/insights-incentives";
import { InsightsJourney } from "@/components/dalila/insights-journey";
import { InsightsLanguage } from "@/components/dalila/insights-language";
import type { AppLocale } from "@/i18n/routing";
import {
  CHANNELS,
  JOURNEY_STEPS,
  LANGUAGES,
  channelGrid,
  formatContinuation,
  journeyGrid,
  languageGrid,
  phaseTwoQuery,
  type ChannelCell,
  type JourneyStep,
  type LanguageCell,
} from "@/lib/dalila-insights-phase-two";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

type Tree = { [key: string]: string | Tree };
const paths = (tree: Tree, prefix = ""): string[] =>
  Object.entries(tree).flatMap(([k, v]) => (typeof v === "string" ? [`${prefix}${k}`] : paths(v, `${prefix}${k}.`)));

function translator(locale: AppLocale) {
  return createTranslator({ locale, messages: locale === "ar" ? ar : fr, namespace: "dalilaInsights" } as never) as unknown as (
    key: string,
    values?: Record<string, string | number>,
  ) => string;
}

const D1 = "2026-11-20";
const D2 = "2026-11-21";
const step = (stepCode: JourneyStep["step"], day: string, n_sessions: number, continuation: number | null = null): JourneyStep => ({
  step: stepCode,
  day,
  n_events: n_sessions * 2,
  n_sessions,
  continuation,
});
const lang = (language: LanguageCell["language"], day: string, n_sessions: number): LanguageCell => ({
  language,
  day,
  n_events: n_sessions,
  n_sessions,
});
const chan = (channel: ChannelCell["channel"], day: string, n_sessions: number): ChannelCell => ({
  channel,
  day,
  n_events: n_sessions,
  n_sessions,
});

describe("phase 2 grids", () => {
  it("puts null, never a zero, where a cell is not released", () => {
    const grid = journeyGrid([step("governorate", D1, 10), step("zone", D1, 8, 0.8), step("governorate", D2, 6)]);
    expect(grid.days).toEqual([D1, D2]);
    expect(grid.rows.map((r) => r.code)).toEqual(["governorate", "zone"]);
    expect(grid.rows[1]!.cells).toEqual([expect.objectContaining({ n_sessions: 8 }), null]);
  });

  it("follows the funnel order whatever the order of the cells", () => {
    const grid = journeyGrid([step("done", D1, 5), step("governorate", D1, 9), step("area", D1, 7)]);
    expect(grid.rows.map((r) => r.code)).toEqual(["governorate", "area", "done"]);
  });

  it("drops a code outside the closed sets instead of showing it", () => {
    expect(channelGrid([{ ...chan("web", D1, 5), channel: "https://x.test" as never }]).rows).toEqual([]);
    expect(languageGrid([{ ...lang("fr", D1, 5), language: "en" as never }]).rows).toEqual([]);
  });

  it("empty input gives an empty grid", () => {
    expect(journeyGrid([])).toEqual({ days: [], rows: [] });
  });

  it("formats a continuation, null stays null (never 0 %)", () => {
    expect(formatContinuation(null, "fr")).toBeNull();
    expect(formatContinuation(0.8, "fr")).toMatch(/80/);
    expect(formatContinuation(0, "fr")).toMatch(/0/);
  });

  it("maps the page window to the phase 2 parameters and drops anything else", () => {
    expect(phaseTwoQuery({ start: "2026-11-01", end: "2026-11-27" }).toString()).toBe("day_from=2026-11-01&day_to=2026-11-27");
    expect(phaseTwoQuery({ start: "2026-13-01", end: "yesterday" }).toString()).toBe("");
  });
});

describe.each(["fr", "ar"] as const)("phase 2 views (%s)", (locale) => {
  const t = translator(locale);
  const html = (node: React.ReactElement) => renderToStaticMarkup(node);

  it("shows « non publié » for an absent journey cell, not 0", () => {
    const out = html(<InsightsJourney cells={[step("governorate", D1, 10), step("zone", D1, 8, 0.8), step("governorate", D2, 6)]} locale={locale} t={t} />);
    expect(out).toContain('data-testid="not-published"');
    expect(out).toContain(t("phaseTwo.notPublished"));
    expect(out).toContain('data-testid="journey-continuation"');
    expect(out).not.toMatch(/>0</);
  });

  it("states the empty journey and language views", () => {
    expect(html(<InsightsJourney cells={[]} locale={locale} t={t} />)).toContain('data-testid="journey-empty"');
    expect(html(<InsightsLanguage cells={[]} locale={locale} t={t} />)).toContain('data-testid="language-empty"');
  });

  it("renders the language cells of both languages", () => {
    const out = html(<InsightsLanguage cells={[lang("fr", D1, 9), lang("ar", D2, 6)]} locale={locale} t={t} />);
    expect(out).toContain(t("phaseTwo.language.codes.fr"));
    expect(out).toContain(t("phaseTwo.language.codes.ar"));
    expect(out).toContain('data-testid="not-published"');
  });

  it("renders channel codes with their labels and a not_collected channel as « non collecté »", () => {
    const ok = html(<InsightsChannel view={{ status: "ok", cells: [chan("web", D1, 7)] }} locale={locale} t={t} />);
    expect(ok).toContain(t("phaseTwo.channel.codes.web"));
    const none = html(<InsightsChannel view={{ status: "not_collected", cells: [] }} locale={locale} t={t} />);
    expect(none).toContain('data-testid="channel-not-collected"');
    expect(none).toContain(t("phaseTwo.notCollected"));
  });

  it("shows « non collecté » for the incentives and no figure", () => {
    const out = html(<InsightsIncentives view={{ status: "not_collected", cells: [] }} t={t} />);
    expect(out).toContain('data-testid="incentives-not-collected"');
    expect(out).toContain(t("phaseTwo.notCollected"));
    expect(out.replace(/<[^>]*>/g, "")).not.toMatch(/\d/);
  });
});

describe("phase 2 messages", () => {
  const frTree = (fr as Tree).dalilaInsights as Tree;
  const arTree = (ar as Tree).dalilaInsights as Tree;

  it("fr and ar have the same keys under phaseTwo", () => {
    const f = paths(frTree.phaseTwo as Tree).sort();
    expect(f.length).toBeGreaterThan(0);
    expect(paths(arTree.phaseTwo as Tree).sort()).toEqual(f);
  });

  it("has a label for every step, language and channel code in both languages", () => {
    for (const tree of [frTree, arTree]) {
      const p = tree.phaseTwo as Tree;
      expect(Object.keys(((p.journey as Tree).steps as Tree)).sort()).toEqual([...JOURNEY_STEPS].sort());
      expect(Object.keys(((p.language as Tree).codes as Tree)).sort()).toEqual([...LANGUAGES].sort());
      expect(Object.keys(((p.channel as Tree).codes as Tree)).sort()).toEqual([...CHANNELS].sort());
    }
  });

  it("has no empty text", () => {
    for (const tree of [frTree, arTree]) {
      for (const key of paths(tree.phaseTwo as Tree)) {
        const value = key.split(".").reduce<string | Tree>((node, part) => (node as Tree)[part]!, tree.phaseTwo as Tree);
        expect((value as string).trim(), key).not.toBe("");
      }
    }
  });
});
