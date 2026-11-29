// @vitest-environment happy-dom
import { NextIntlClientProvider } from "next-intl";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const holder = vi.hoisted(() => ({ fake: null as null | { lib: unknown } }));

vi.mock("@/app/[locale]/(dalila)/dalila/actions", () => ({
  converse: vi.fn(),
  converseSpoken: vi.fn(),
  resume: vi.fn(),
}));
vi.mock("@/app/[locale]/(dalila)/dalila/map-actions", () => ({ loadZoneLots: vi.fn() }));
vi.mock("@/app/[locale]/(dalila)/dalila/assistant-actions", () => ({
  askAssistant: vi.fn(),
  askAssistantSpoken: vi.fn(),
  forgetAssistant: vi.fn(),
}));
vi.mock("maplibre-gl", () => ({
  get default() {
    return holder.fake!.lib;
  },
}));

import { converse } from "@/app/[locale]/(dalila)/dalila/actions";
import { DalilaWorkspace } from "@/components/dalila/dalila-workspace";
import { mergeMessages, type Messages } from "@/i18n/messages";
import type { AppLocale } from "@/i18n/routing";
import type { RankedLot, Reply } from "@/lib/dalila-conversation";
import type { ZoneLotsResult, ZoneMarker } from "@/lib/dalila-map-types";
import { intlLocale } from "@/lib/format";
import ar from "@/messages/ar.json";
import en from "@/messages/en.json";
import fr from "@/messages/fr.json";
import { createFakeMaplibre } from "./fake-maplibre";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const KEPT = "0123456789abcdef0123456789abcdef";
const ZONE_CODE = 7;
const ARABIZI = "n7eb 5000 m2";

const MESSAGES: Record<"fr" | "ar" | "en", Messages> = {
  fr: fr as Messages,
  ar: ar as Messages,
  en: mergeMessages(fr as Messages, en as Messages),
};

const ZONE: ZoneMarker = {
  code: ZONE_CODE,
  name_fr: "Zone fr",
  name_ar: "منطقة",
  centre: { lon: 10.5, lat: 35.5 },
  centre_status: "ok",
  has_outline: false,
  sources: [],
};

const SIZE = 0.1;
/** Lot ids 11..15 sit at longitudes 10.0, 10.2, ... on one latitude; lots 21 and 22 have no footprint. */
const lonOf = (lotId: number) => 10 + (lotId - 11) * 0.2;
const square = (lon: number, lat: number) => ({
  type: "Polygon",
  coordinates: [[[lon, lat], [lon + SIZE, lat], [lon + SIZE, lat + SIZE], [lon, lat + SIZE], [lon, lat]]],
});
const centreOfLot = (lotId: number): [number, number] => [lonOf(lotId) + SIZE / 2, 35 + SIZE / 2];

const ZONE_LOTS: ZoneLotsResult = {
  ok: true,
  data: {
    zone_code: ZONE_CODE,
    data_version: null,
    unmatched_footprints: [],
    lots: [11, 12, 13, 14, 15].map((id) => ({
      lot_id: id,
      lot_number: String(id),
      state_code: 1,
      code_meanings: "",
      footprint_status: "ok" as const,
      footprints: [{ status: "ok" as const, geometry: square(lonOf(id), 35), sources: [] }],
      sources: [],
    })).concat(
      [21, 22].map((id) => ({
        lot_id: id,
        lot_number: String(id),
        state_code: 1,
        code_meanings: "",
        footprint_status: "missing" as never,
        footprints: [],
        sources: [],
      })),
    ),
  },
};

function lot(rank: number, lotId: number, score: string): RankedLot {
  return {
    rank,
    lot_id: lotId,
    zone_code: ZONE_CODE,
    zone_name_fr: null,
    zone_name_ar: null,
    area: 5000,
    score,
    max_score: "10",
  };
}

const CHOICE = { key: "flow:more", labels: { fr: "Voir autrement", ar: "عرض آخر", en: "See another way", de: "Anders anzeigen", tr: "Başka göster" }, value: null };

function reply(step: Reply["step"], ranked: RankedLot[], choices: Reply["choices"]): Reply {
  return {
    conversation_id: KEPT,
    language: "fr",
    step,
    text: "Texte",
    tags: [],
    choices,
    ranked,
    candidates: ranked.length,
    outcome: ranked.length > 0 ? "ranked" : "question",
    model_written: false,
    grounding_problems: [],
    simulated: false,
  } as Reply;
}

// The agent's order is not the order of the ids, nor of the scores.
const FIRST = [lot(1, 13, "7"), lot(2, 11, "9"), lot(3, 12, "8")];
const SECOND = [lot(1, 15, "6"), lot(2, 14, "9")];

let container: HTMLDivElement;
let root: Root;
let fake: ReturnType<typeof createFakeMaplibre>;
let loadLots: ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.clearAllMocks();
  fake = createFakeMaplibre();
  holder.fake = fake;
  loadLots = vi.fn(async () => ZONE_LOTS);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

async function mountWorkspace(locale: AppLocale) {
  await act(async () => {
    root.render(
      <NextIntlClientProvider
        locale={intlLocale(locale)}
        messages={MESSAGES[locale as "fr" | "ar" | "en"] as never}
      >
        <DalilaWorkspace
          initialMode="guided"
          locale={locale}
          zones={[ZONE]}
          basemap={null}
          initialReply={reply("area", [], [CHOICE])}
          loadLots={loadLots as never}
          loadMapLib={async () => ({ default: fake.lib })}
        />
      </NextIntlClientProvider>,
    );
  });
  expect(fake.maps).toHaveLength(1);
  await act(async () => {
    fake.maps[0].fire("load");
  });
}

async function submitArea(text: string) {
  const box = container.querySelector<HTMLTextAreaElement>('.dalila-conversation textarea[name="text"]')!;
  const setValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!;
  await act(async () => {
    setValue.call(box, text);
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => {
    box.closest("form")!.querySelector<HTMLButtonElement>('button[type="submit"]')!.click();
  });
}

async function clickChoice() {
  await act(async () => {
    container.querySelector<HTMLButtonElement>('button[data-choice="flow:more"]')!.click();
  });
}

const liveMarkers = () => fake.markers.filter((m) => !m.removed);
const markerLabel = (m: (typeof fake.markers)[number]) => m.options.element as HTMLElement;
// the cards of the current reply: the thread keeps the ones of the earlier turns above it
const cards = () =>
  [...container.querySelectorAll('.dmsg-dalila[data-latest] .ranked-card')].map((li) => li.getAttribute("data-lot"));
const listRows = () => [...container.querySelectorAll(".dalila-map-ranked li")];
const lotsData = () =>
  (fake.maps[0].getSource("dalila-lots")!.data as { features: { properties: { lot_id: number; rank: number } }[] })
    .features;

function expectCentres(markers: (typeof fake.markers), lotIds: number[]) {
  expect(markers).toHaveLength(lotIds.length);
  lotIds.forEach((id, i) => {
    expect(markers[i].lngLat![0]).toBeCloseTo(centreOfLot(id)[0], 6);
    expect(markers[i].lngLat![1]).toBeCloseTo(centreOfLot(id)[1], 6);
  });
}

function expectFitContains(lotIds: number[]) {
  const [[w, s], [e, n]] = fake.maps[0].fitCalls.at(-1)!.bounds as [[number, number], [number, number]];
  for (const id of lotIds) {
    expect(w).toBeLessThanOrEqual(lonOf(id));
    expect(e).toBeGreaterThanOrEqual(lonOf(id) + SIZE);
    expect(s).toBeLessThanOrEqual(35);
    expect(n).toBeGreaterThanOrEqual(35 + SIZE);
  }
}

describe.each(["fr", "ar", "en"] as const)("scripted Arabizi demo (%s)", (locale) => {
  const messages = MESSAGES[locale] as unknown as typeof fr;

  it("test_arabizi_demo_request_shows_three_ranked_lots_on_map", async () => {
    vi.mocked(converse).mockResolvedValueOnce({
      reply: reply("ranked", FIRST, [CHOICE]),
      error: null,
      text: "",
    });
    await mountWorkspace(locale);
    expect(cards()).toEqual([]);
    expect(liveMarkers()).toHaveLength(0);

    await submitArea(ARABIZI);

    expect(converse).toHaveBeenCalledTimes(1);
    const form = vi.mocked(converse).mock.calls[0][1] as FormData;
    expect(form.get("text")).toBe(ARABIZI);

    // The conversation shows three cards, in the agent's order
    expect(cards()).toEqual(["13", "11", "12"]);
    // The zone was read once
    expect(loadLots).toHaveBeenCalledTimes(1);
    expect(loadLots).toHaveBeenCalledWith(ZONE_CODE);

    // Three numbered markers, bound to the lots at their footprint centres
    const markers = liveMarkers();
    expect(markers.map((m) => markerLabel(m).textContent)).toEqual(["1", "2", "3"]);
    expect(markers.map((m) => markerLabel(m).dataset.lot)).toEqual(["13", "11", "12"]);
    expectCentres(markers, [13, 11, 12]);
    expect(markerLabel(markers[0]).getAttribute("aria-label")).toBe(
      messages.dalila.map.rankMarker.replace("{rank}", "1").replace("{lot}", "13"),
    );

    // The lots source marks the three with their rank and the others with 0
    const byLot = new Map(lotsData().map((f) => [f.properties.lot_id, f.properties.rank]));
    expect(byLot.get(13)).toBe(1);
    expect(byLot.get(11)).toBe(2);
    expect(byLot.get(12)).toBe(3);
    expect(byLot.get(14)).toBe(0);
    expect(byLot.get(15)).toBe(0);

    // The map fits the three footprints
    expectFitContains([11, 12, 13]);

    // The map's ranked list shows three placed rows, in the same order
    const rows = listRows();
    expect(rows.map((r) => r.getAttribute("data-lot"))).toEqual(["13", "11", "12"]);
    expect(rows.map((r) => r.getAttribute("data-rank"))).toEqual(["1", "2", "3"]);
    expect(rows.map((r) => r.getAttribute("data-placed"))).toEqual(["true", "true", "true"]);

    // RTL mirrors the controls
    const positions = fake.maps[0].controls.map((c) => c.position);
    expect(positions).toEqual(locale === "ar" ? ["top-left", "bottom-left"] : ["top-right", "bottom-right"]);
  });

  it("test_second_turn_updates_the_map", async () => {
    vi.mocked(converse)
      .mockResolvedValueOnce({ reply: reply("ranked", FIRST, [CHOICE]), error: null, text: "" })
      .mockResolvedValueOnce({ reply: reply("ranked", SECOND, [CHOICE]), error: null, text: "" });
    await mountWorkspace(locale);
    await submitArea(ARABIZI);
    const firstMarkers = liveMarkers();
    expect(firstMarkers).toHaveLength(3);
    const fitsBefore = fake.maps[0].fitCalls.length;

    await clickChoice();

    expect(converse).toHaveBeenCalledTimes(2);
    expect((vi.mocked(converse).mock.calls[1][1] as FormData).get("choice")).toBe("flow:more");
    expect(cards()).toEqual(["15", "14"]);

    // Old markers removed, new ones follow the new order
    expect(firstMarkers.every((m) => m.removed)).toBe(true);
    const markers = liveMarkers();
    expect(markers.map((m) => markerLabel(m).textContent)).toEqual(["1", "2"]);
    expect(markers.map((m) => markerLabel(m).dataset.lot)).toEqual(["15", "14"]);
    expectCentres(markers, [15, 14]);

    const byLot = new Map(lotsData().map((f) => [f.properties.lot_id, f.properties.rank]));
    expect(byLot.get(15)).toBe(1);
    expect(byLot.get(14)).toBe(2);
    expect(byLot.get(11)).toBe(0);
    expect(byLot.get(13)).toBe(0);

    expect(fake.maps[0].fitCalls.length).toBe(fitsBefore + 1);
    expectFitContains([14, 15]);
    expect(loadLots).toHaveBeenCalledTimes(1);

    expect(listRows().map((r) => r.getAttribute("data-lot"))).toEqual(["15", "14"]);
  });
});

describe("scripted demo, pins that share a position", () => {
  async function offsetsFor(locale: "fr" | "ar") {
    // Two lots without a footprint both fall back to the zone centre
    vi.mocked(converse).mockResolvedValueOnce({
      reply: reply("ranked", [lot(1, 21, "9"), lot(2, 22, "8")], [CHOICE]),
      error: null,
      text: "",
    });
    await mountWorkspace(locale);
    await submitArea(ARABIZI);
    const markers = liveMarkers();
    expect(markers.map((m) => markerLabel(m).dataset.approximate)).toEqual(["true", "true"]);
    return markers.map((m) => (m.options as { offset: [number, number] }).offset);
  }

  it("test_approximate_pins_stack_above_the_point_in_rank_order", async () => {
    const ltr = await offsetsFor("fr");
    expect(ltr).toEqual([
      [0, -56],
      [0, -26],
    ]);
    act(() => root.unmount());
    container.remove();
    fake = createFakeMaplibre();
    holder.fake = fake;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    const rtl = await offsetsFor("ar");
    expect(rtl).toEqual([
      [0, -56],
      [0, -26],
    ]);
  });
});
