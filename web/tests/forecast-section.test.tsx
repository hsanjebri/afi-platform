import { createTranslator } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({ locale: "fr", payload: null as unknown, error: null as Error | null }));

vi.mock("next-intl/server", async () => {
  const fr = (await import("@/messages/fr.json")).default;
  const ar = (await import("@/messages/ar.json")).default;
  return {
    getLocale: async () => state.locale,
    getTranslations: async () =>
      createTranslator({ locale: state.locale, messages: state.locale === "ar" ? ar : fr } as never),
  };
});

vi.mock("@/lib/api", () => {
  class ApiUnavailable extends Error {}
  return {
    ApiUnavailable,
    apiGet: async () => {
      if (state.error) throw state.error;
      return state.payload;
    },
  };
});

import { ForecastSection } from "@/components/rassed/forecast-section";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const render = async () =>
  renderToStaticMarkup(await ForecastSection({ query: new URLSearchParams(), raw: {} as never }));

describe("ForecastSection resilience", () => {
  beforeEach(() => {
    state.error = null;
    vi.spyOn(console, "error").mockImplementation(() => {});
  });
  afterEach(() => vi.restoreAllMocks());

  it.each([
    ["fr", fr],
    ["ar", ar],
  ] as const)("a malformed payload renders the unavailable state in %s, logging the type only", async (locale, m) => {
    state.locale = locale;
    state.payload = { zones: "SECRET-PAYLOAD" };
    const html = await render();
    expect(html).toContain(m.charts.forecast.unavailableTitle);
    const logged = JSON.stringify(vi.mocked(console.error).mock.calls);
    expect(logged).not.toContain("SECRET-PAYLOAD");
  });

  it("any other fetch error renders the unavailable state", async () => {
    state.locale = "fr";
    state.error = new TypeError("boom");
    expect(await render()).toContain(fr.charts.forecast.unavailableTitle);
  });
});
