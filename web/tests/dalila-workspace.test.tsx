// @vitest-environment happy-dom
import { NextIntlClientProvider } from "next-intl";
import { act, isValidElement, type ReactElement, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({
  locale: "fr",
  apiGet: null as null | ((path: string) => Promise<unknown>),
  fake: null as null | { lib: unknown },
}));

vi.mock("next-intl/server", async () => {
  const { createTranslator } = await import("next-intl");
  const fr = (await import("@/messages/fr.json")).default;
  const ar = (await import("@/messages/ar.json")).default;
  return {
    getLocale: async () => state.locale,
    getTranslations: async (namespace: string) =>
      createTranslator({ locale: state.locale, messages: state.locale === "ar" ? ar : fr, namespace } as never),
  };
});
vi.mock("@/lib/api", () => ({
  ApiUnavailable: class ApiUnavailable extends Error {},
  apiGet: (path: string) => state.apiGet!(path),
}));
vi.mock("@/app/[locale]/(dalila)/dalila/actions", () => ({
  converse: vi.fn(),
  converseSpoken: vi.fn(),
  resume: vi.fn(),
}));
vi.mock("@/app/[locale]/(dalila)/dalila/map-actions", () => ({ loadZoneLots: vi.fn() }));
vi.mock("maplibre-gl", () => ({
  get default() {
    return state.fake!.lib;
  },
}));

import { converse } from "@/app/[locale]/(dalila)/dalila/actions";
import Page from "@/app/[locale]/(dalila)/dalila/page";
import { DalilaWorkspace } from "@/components/dalila/dalila-workspace";
import type { AppLocale } from "@/i18n/routing";
import type { RankedLot, Reply } from "@/lib/dalila-conversation";
import type { ZoneMarker } from "@/lib/dalila-map-types";
import { intlLocale } from "@/lib/format";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import { createFakeMaplibre } from "./fake-maplibre";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const KEPT = "0123456789abcdef0123456789abcdef";

function zone(code: number): ZoneMarker {
  return {
    code,
    name_fr: `Zone fr ${code}`,
    name_ar: `منطقة ${code}`,
    centre: { lon: 10, lat: 35 },
    centre_status: "ok",
    has_outline: false,
    sources: [],
  };
}

function lot(rank: number, lotId: number): RankedLot {
  return {
    rank,
    lot_id: lotId,
    zone_code: 1,
    zone_name_fr: null,
    zone_name_ar: null,
    area: 1000,
    score: "8",
    max_score: "10",
  };
}

function reply(ranked: RankedLot[]): Reply {
  return {
    conversation_id: KEPT,
    language: "fr",
    step: "area",
    text: "Texte",
    tags: [],
    choices: [],
    ranked,
    candidates: ranked.length,
    outcome: "question",
    model_written: false,
    grounding_problems: [],
    simulated: false,
  };
}

const THREE = [lot(1, 11), lot(2, 12), lot(3, 13)];

function wrap(locale: AppLocale, node: ReactNode) {
  return (
    <NextIntlClientProvider locale={intlLocale(locale)} messages={(locale === "ar" ? ar : fr) as never}>
      {node}
    </NextIntlClientProvider>
  );
}

function staticWorkspace(locale: AppLocale, props: { zones: ZoneMarker[] | null; initialReply?: Reply | null }) {
  return renderToStaticMarkup(wrap(locale, <DalilaWorkspace locale={locale} basemap={null} initialMode="guided" {...props} />));
}

const SYNTAX = () => new SyntaxError("Unexpected end of JSON input");

/** The props of the first element of a given component name in a rendered tree. */
function findProps(node: ReactNode, name: string): Record<string, unknown> | null {
  if (Array.isArray(node)) {
    for (const child of node) {
      const found = findProps(child, name);
      if (found) return found;
    }
    return null;
  }
  if (!isValidElement(node)) return null;
  const el = node as ReactElement<Record<string, unknown>>;
  if (typeof el.type === "function" && (el.type as { name: string }).name === name) return el.props;
  return findProps(el.props.children as ReactNode, name);
}

async function pageProps(locale = "fr") {
  state.locale = locale;
  const tree = await Page({ params: Promise.resolve({ locale }) });
  const props = findProps(tree, "DalilaWorkspace");
  expect(props).not.toBeNull();
  return { tree, props: props! };
}

const ENV_KEYS = ["DALILA_MAP_BASEMAP_URL", "DALILA_MAP_BASEMAP_ATTRIBUTION"] as const;

beforeEach(() => {
  vi.clearAllMocks();
  state.locale = "fr";
  state.apiGet = async () => ({ zones: [zone(1)] });
  for (const k of ENV_KEYS) delete process.env[k];
});

afterEach(() => {
  for (const k of ENV_KEYS) delete process.env[k];
});

describe.each(["fr", "ar"] as const)("workspace static render (%s)", (locale) => {
  it("test_conversation_then_map_in_dom_order", () => {
    const html = staticWorkspace(locale, { zones: [zone(1)] });
    const chat = html.indexOf("dalila-workspace-chat");
    const map = html.indexOf("dalila-workspace-map");
    expect(chat).toBeGreaterThan(-1);
    expect(map).toBeGreaterThan(chat);
    expect(html.indexOf("dalila-conversation")).toBeGreaterThan(chat);
    expect(html.indexOf("dalila-conversation")).toBeLessThan(map);
  });

  it("test_assistant_is_the_default_and_guided_is_one_click_away", () => {
    const messages = (locale === "ar" ? ar : fr) as typeof fr;
    const html = renderToStaticMarkup(
      wrap(locale, <DalilaWorkspace locale={locale} basemap={null} zones={[zone(1)]} />),
    );
    const chat = html.indexOf("dalila-workspace-chat");
    expect(html.indexOf("dalila-chat")).toBeGreaterThan(chat);
    expect(html.indexOf("dalila-chat")).toBeLessThan(html.indexOf("dalila-workspace-map"));
    expect(html).toContain(messages.dalila.assistant.title);
    expect(html).toContain(messages.dalila.assistant.modeGuided);
    expect(html).not.toContain("dalila-conversation");
  });

  it("test_initial_ranked_lots_reach_the_map_list", () => {
    const html = staticWorkspace(locale, { zones: [zone(1)], initialReply: reply(THREE) });
    const list = html.slice(html.indexOf("dalila-map-ranked"));
    expect(list.match(/data-rank="\d"/g)).toHaveLength(3);
    expect(list.indexOf('data-lot="11"')).toBeLessThan(list.indexOf('data-lot="12"'));
    expect(list.indexOf('data-lot="12"')).toBeLessThan(list.indexOf('data-lot="13"'));
  });

  it("test_zones_unavailable_keeps_conversation", () => {
    const html = staticWorkspace(locale, { zones: null });
    const messages = (locale === "ar" ? ar : fr) as typeof fr;
    expect(html).toContain(messages.dalila.conversation.start);
    expect(html).toContain(messages.dalila.map.zonesUnavailable);
  });
});

describe("live ranked updates", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    state.fake = createFakeMaplibre();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });
  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("test_submitted_turn_updates_the_map_list", async () => {
    vi.mocked(converse).mockResolvedValueOnce({ reply: reply(THREE), error: null, text: "" });
    await act(async () => {
      root.render(
        wrap(
          "fr",
          <DalilaWorkspace
            locale="fr"
            zones={[zone(1)]}
            basemap={null}
            initialReply={reply([])}
            initialMode="guided"
            loadLots={async () => ({ ok: false, reason: "unavailable" })}
            loadMapLib={async () => ({ default: (state.fake as { lib: never }).lib })}
          />,
        ),
      );
    });
    const rows = () => [...container.querySelectorAll(".dalila-map-ranked li")].map((li) => li.getAttribute("data-lot"));
    expect(rows()).toEqual([]);

    const input = container.querySelector<HTMLInputElement>('input[name="text"]')!;
    const send = input.closest("p")!.querySelector<HTMLButtonElement>('button[type="submit"]')!;
    await act(async () => {
      input.value = "1200";
      send.click();
    });
    expect(converse).toHaveBeenCalledTimes(1);
    expect(rows()).toEqual(["11", "12", "13"]);

    vi.mocked(converse).mockResolvedValueOnce({ reply: reply([lot(1, 21), lot(2, 22)]), error: null, text: "" });
    await act(async () => {
      container.querySelector<HTMLInputElement>('input[name="text"]')!.value = "1500";
      container.querySelector<HTMLButtonElement>('p.field button[type="submit"]')!.click();
    });
    expect(rows()).toEqual(["21", "22"]);
  });
});

describe("mode switch", () => {
  it("test_switch_shows_the_guided_flow_and_back", async () => {
    state.fake = createFakeMaplibre();
    const container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);
    await act(async () => {
      root.render(wrap("fr", <DalilaWorkspace locale="fr" zones={[zone(1)]} basemap={null} />));
    });
    expect(container.querySelector(".dalila-chat")).not.toBeNull();
    expect(container.querySelector(".dalila-conversation")).toBeNull();
    const button = (label: string) =>
      [...container.querySelectorAll<HTMLButtonElement>(".dalila-workspace-modes button")].find(
        (b) => b.textContent === label,
      )!;
    await act(async () => button(fr.dalila.assistant.modeGuided).click());
    expect(container.querySelector(".dalila-conversation")).not.toBeNull();
    expect(container.querySelector(".dalila-chat")).toBeNull();
    await act(async () => button(fr.dalila.assistant.modeAssistant).click());
    expect(container.querySelector(".dalila-chat")).not.toBeNull();
    act(() => root.unmount());
    container.remove();
  });
});

describe("page", () => {
  it("test_page_passes_zones_on_success", async () => {
    const { props } = await pageProps();
    expect(props.zones).toEqual([zone(1)]);
  });

  it("test_page_passes_null_zones_on_api_failure", async () => {
    state.apiGet = async () => {
      throw new Error("down");
    };
    const { props } = await pageProps();
    expect(props.zones).toBeNull();
  });

  it("test_page_passes_null_zones_on_malformed_body", async () => {
    state.apiGet = async () => ({ zones: [{ code: "x" }] });
    expect((await pageProps()).props.zones).toBeNull();
    state.apiGet = async () => "not an object";
    expect((await pageProps()).props.zones).toBeNull();
  });

  it("test_page_truncated_json_gives_null_zones", async () => {
    state.apiGet = async () => {
      throw SYNTAX();
    };
    const { tree, props } = await pageProps();
    expect(props.zones).toBeNull();
    const html = renderToStaticMarkup(wrap("fr", tree as ReactElement));
    expect(html).toContain(fr.dalila.assistant.title);
    expect(html).toContain(fr.dalila.map.zonesUnavailable);
  });

  it("test_page_read_error_gives_null_zones", async () => {
    state.apiGet = async () => {
      throw new TypeError("terminated");
    };
    const { tree, props } = await pageProps();
    expect(props.zones).toBeNull();
    expect(renderToStaticMarkup(wrap("fr", tree as ReactElement))).toContain(fr.dalila.assistant.title);
  });

  it("test_page_rethrows_next_control_flow_errors", async () => {
    const redirectError = Object.assign(new Error("NEXT_REDIRECT"), { digest: "NEXT_REDIRECT;replace;/x;307;" });
    state.apiGet = async () => {
      throw redirectError;
    };
    await expect(Page({ params: Promise.resolve({ locale: "fr" }) })).rejects.toBe(redirectError);
  });

  it("test_page_reads_basemap_from_env", async () => {
    expect((await pageProps()).props.basemap).toBeNull();
    process.env.DALILA_MAP_BASEMAP_URL = "https://tiles.example.test/{z}/{x}/{y}.png";
    process.env.DALILA_MAP_BASEMAP_ATTRIBUTION = "Invented tiles";
    expect((await pageProps()).props.basemap).toEqual({
      url: "https://tiles.example.test/{z}/{x}/{y}.png",
      attribution: "Invented tiles",
    });
    process.env.DALILA_MAP_BASEMAP_URL = "http://tiles.example.test/{z}/{x}/{y}.png";
    expect((await pageProps()).props.basemap).toBeNull();
    delete process.env.DALILA_MAP_BASEMAP_URL;
    delete process.env.DALILA_MAP_BASEMAP_ATTRIBUTION;
    expect((await pageProps()).props.basemap).toBeNull();
  });
});
