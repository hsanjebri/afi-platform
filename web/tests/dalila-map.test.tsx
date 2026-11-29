// @vitest-environment happy-dom
import { NextIntlClientProvider } from "next-intl";
import { act, StrictMode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const holder = vi.hoisted(() => ({ fake: null as null | { lib: unknown } }));

vi.mock("maplibre-gl", () => ({
  get default() {
    return holder.fake!.lib;
  },
}));
vi.mock("@/app/[locale]/(dalila)/dalila/map-actions", () => ({ loadZoneLots: vi.fn() }));

import { DalilaMap } from "@/components/dalila/dalila-map";
import type { AppLocale } from "@/i18n/routing";
import type { RankedLot, ZoneLotsResult, ZoneMarker } from "@/lib/dalila-map-types";
import { intlLocale } from "@/lib/format";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import { createFakeMaplibre } from "./fake-maplibre";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const square = (lon: number, lat: number) => ({
  type: "Polygon",
  coordinates: [[[lon, lat], [lon + 0.1, lat], [lon + 0.1, lat + 0.1], [lon, lat + 0.1], [lon, lat]]],
});

function zone(code: number, lon: number, lat: number): ZoneMarker {
  return {
    code,
    name_fr: `Zone fr ${code}`,
    name_ar: `منطقة ${code}`,
    centre: { lon, lat },
    centre_status: "ok",
    has_outline: false,
    sources: [],
  };
}

const ZONES = [zone(1, 10, 35), zone(2, 9, 36)];

function ranked(rank: number, lotId: number, zoneCode: number | null = 1): RankedLot {
  return {
    rank,
    lot_id: lotId,
    zone_code: zoneCode,
    zone_name_fr: null,
    zone_name_ar: null,
    area: 1000,
    score: "8",
    max_score: "10",
  };
}

const THREE = [ranked(1, 11), ranked(2, 12), ranked(3, 13)];

function zoneLots(code: number, ids: number[]): ZoneLotsResult {
  return {
    ok: true,
    data: {
      zone_code: code,
      data_version: null,
      unmatched_footprints: [],
      lots: ids.map((id, i) => ({
        lot_id: id,
        lot_number: String(id),
        state_code: 1,
        code_meanings: "",
        footprint_status: "ok" as const,
        footprints: [{ status: "ok" as const, geometry: square(10 + i / 5, 35), sources: [] }],
        sources: [],
      })),
    },
  };
}

let container: HTMLDivElement;
let root: Root;
let fake: ReturnType<typeof createFakeMaplibre>;

beforeEach(() => {
  fake = createFakeMaplibre();
  holder.fake = fake;
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

interface Props {
  locale?: AppLocale;
  zones?: ZoneMarker[] | null;
  ranked?: RankedLot[];
  loadLots?: (code: number) => Promise<ZoneLotsResult>;
  loadMapLib?: () => Promise<{ default: typeof fake.lib }>;
  initialZoneLots?: ReadonlyMap<number, ZoneLotsResult>;
}

function ui(p: Props) {
  const locale = p.locale ?? "fr";
  return (
    <NextIntlClientProvider locale={intlLocale(locale)} messages={(locale === "ar" ? ar : fr) as never}>
      <DalilaMap
        locale={locale}
        zones={p.zones === undefined ? ZONES : p.zones}
        ranked={p.ranked ?? []}
        basemap={null}
        loadLots={p.loadLots ?? (async () => ({ ok: false, reason: "unavailable" }))}
        loadMapLib={p.loadMapLib}
        initialZoneLots={p.initialZoneLots}
      />
    </NextIntlClientProvider>
  );
}

async function mount(p: Props = {}) {
  await act(async () => {
    root.render(ui(p));
  });
}

async function rerender(p: Props) {
  await act(async () => {
    root.render(ui(p));
  });
}

const ready = () => ({ default: fake.lib });

function deferred<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((r) => (resolve = r));
  return { promise, resolve };
}

describe("DalilaMap", () => {
  it("test_mounts_with_default_style", async () => {
    await mount();
    expect(fake.maps).toHaveLength(1);
    const style = (fake.maps[0].options as { style: { sources: object; glyphs?: string } }).style;
    expect(style.glyphs).toBeUndefined();
    expect(JSON.stringify(style)).not.toContain("http");
    expect(fake.setRTLTextPlugin.calls).toHaveLength(0);
  });

  it("test_loads_lots_once_per_ranked_zone", async () => {
    const loadLots = vi.fn(async (code: number) => zoneLots(code, [11, 12, 13, 21]));
    await mount({ ranked: THREE, loadLots, loadMapLib: async () => ready() });
    expect(loadLots).toHaveBeenCalledTimes(1);
    expect(loadLots).toHaveBeenCalledWith(1);
    await rerender({ ranked: [...THREE, ranked(4, 21, 2)], loadLots, loadMapLib: async () => ready() });
    expect(loadLots).toHaveBeenCalledTimes(2);
    expect(loadLots).toHaveBeenLastCalledWith(2);
  });

  it("test_three_ranked_lots_highlighted", async () => {
    await mount({ ranked: THREE, initialZoneLots: new Map([[1, zoneLots(1, [11, 12, 13])]]) });
    const map = fake.maps[0];
    await act(async () => map.fire("load"));
    expect(fake.markers.filter((m) => !m.removed).map((m) => (m.options.element as HTMLElement).textContent)).toEqual(["1", "2", "3"]);
    const lots = map.getSource("dalila-lots")!.data as { features: { properties: { rank: number } }[] };
    expect(lots.features.filter((f) => f.properties.rank > 0)).toHaveLength(3);
    expect(map.fitCalls).toHaveLength(1);
  });

  it("test_engine_failure_shows_notice_and_lists", async () => {
    const lib = {
      Map: class {
        constructor() {
          throw new Error("no webgl");
        }
      },
    } as unknown as typeof fake.lib;
    await mount({ ranked: THREE, loadMapLib: async () => ({ default: lib }) });
    const notice = container.querySelector(".dalila-map-notice");
    expect(notice?.textContent).toBe(fr.dalila.map.unavailable);
    expect(container.querySelector(".dalila-map-canvas")).toBeNull();
    expect(container.querySelectorAll(".dalila-map-ranked li")).toHaveLength(3);
    expect(container.querySelectorAll(".dalila-map-zones button")).toHaveLength(2);
  });

  it("test_zone_button_loads_and_selects", async () => {
    const loadLots = vi.fn(async (code: number) => zoneLots(code, [11]));
    await mount({ loadLots, loadMapLib: async () => ready() });
    expect(loadLots).not.toHaveBeenCalled();
    const buttons = container.querySelectorAll<HTMLButtonElement>(".dalila-map-zones button");
    expect(buttons[1].getAttribute("aria-pressed")).toBe("false");
    await act(async () => buttons[1].click());
    expect(loadLots).toHaveBeenCalledWith(2);
    expect(container.querySelectorAll<HTMLButtonElement>(".dalila-map-zones button")[1].getAttribute("aria-pressed")).toBe("true");
    expect(container.querySelectorAll<HTMLButtonElement>(".dalila-map-zones button")[0].getAttribute("aria-pressed")).toBe("false");
  });

  it("test_zone_click_on_map_selects_zone", async () => {
    const loadLots = vi.fn(async (code: number) => zoneLots(code, [11]));
    await mount({ loadLots, loadMapLib: async () => ready() });
    await act(async () => fake.maps[0].fire("load"));
    await act(async () =>
      fake.maps[0].fire("click", { features: [{ properties: { code: 2 } }] }, "dalila-zones-circle"),
    );
    expect(loadLots).toHaveBeenCalledWith(2);
  });

  it("test_failed_zone_retried_only_on_pick", async () => {
    const loadLots = vi
      .fn<(code: number) => Promise<ZoneLotsResult>>()
      .mockRejectedValueOnce(new Error("boom"))
      .mockResolvedValue(zoneLots(1, [11, 12, 13]));
    await mount({ ranked: THREE, loadLots, loadMapLib: async () => ready() });
    expect(loadLots).toHaveBeenCalledTimes(1);
    // a re-render with the same ranked lots (new array) does not retry
    await rerender({ ranked: [...THREE], loadLots, loadMapLib: async () => ready() });
    expect(loadLots).toHaveBeenCalledTimes(1);
    const first = container.querySelector<HTMLButtonElement>(".dalila-map-zones button")!;
    await act(async () => first.click());
    expect(loadLots).toHaveBeenCalledTimes(2);
  });

  it("test_rtl_controls_and_labels_in_arabic", async () => {
    await mount({
      locale: "ar",
      ranked: THREE,
      initialZoneLots: new Map([[1, zoneLots(1, [11, 12, 13])]]),
    });
    const map = fake.maps[0];
    expect(map.controls.map((c) => c.position)).toEqual(["top-left", "bottom-left"]);
    expect((map.options as { locale: Record<string, string> }).locale["NavigationControl.ZoomIn"]).toBe(
      ar.dalila.map.controls.zoomIn,
    );
    await act(async () => map.fire("load"));
    const label = (fake.markers[0].options.element as HTMLElement).getAttribute("aria-label")!;
    expect(label).toBe(ar.dalila.map.rankMarker.replace("{rank}", "1").replace("{lot}", "11"));
    expect(label).not.toBe(fr.dalila.map.rankMarker.replace("{rank}", "1").replace("{lot}", "11"));
  });

  it("test_unmount_destroys_engine", async () => {
    await mount();
    expect(fake.maps[0].removed).toBe(false);
    act(() => root.unmount());
    expect(fake.maps[0].removed).toBe(true);
    root = createRoot(container);
  });

  it("test_view_before_import_resolves_is_drawn", async () => {
    const gate = deferred<{ default: typeof fake.lib }>();
    await mount({ loadMapLib: () => gate.promise });
    expect(fake.maps).toHaveLength(0);
    await act(async () => gate.resolve(ready()));
    expect(fake.maps).toHaveLength(1);
    await act(async () => fake.maps[0].fire("load"));
    const zones = fake.maps[0].getSource("dalila-zones")!.data as { features: unknown[] };
    expect(zones.features).toHaveLength(2);
    expect(fake.maps[0].fitCalls).toHaveLength(1);
  });

  it("test_lots_loaded_during_import_are_drawn", async () => {
    const gate = deferred<{ default: typeof fake.lib }>();
    const loadLots = vi.fn(async (code: number) => zoneLots(code, [11, 12, 13]));
    await mount({ ranked: THREE, loadLots, loadMapLib: () => gate.promise });
    expect(loadLots).toHaveBeenCalledTimes(1);
    expect(fake.maps).toHaveLength(0);
    await act(async () => gate.resolve(ready()));
    await act(async () => fake.maps[0].fire("load"));
    expect(fake.markers.filter((m) => !m.removed)).toHaveLength(3);
  });

  it("test_unmount_before_import_resolves_destroys_engine", async () => {
    const gate = deferred<{ default: typeof fake.lib }>();
    await mount({ loadMapLib: () => gate.promise });
    act(() => root.unmount());
    await act(async () => gate.resolve(ready()));
    expect(fake.maps).toHaveLength(0);
    root = createRoot(container);
  });

  it("test_strict_mode_double_mount_leaves_one_live_map", async () => {
    const gate = deferred<{ default: typeof fake.lib }>();
    await act(async () => {
      root.render(<StrictMode>{ui({ loadMapLib: () => gate.promise })}</StrictMode>);
    });
    expect(fake.maps).toHaveLength(0);
    await act(async () => gate.resolve(ready()));
    expect(fake.maps.filter((m) => !m.removed)).toHaveLength(1);
  });

  it("test_late_lots_for_deselected_zone_only_fill_cache", async () => {
    const late = deferred<ZoneLotsResult>();
    const loadLots = vi.fn((code: number) => (code === 1 ? late.promise : Promise.resolve(zoneLots(code, [21]))));
    await mount({ loadLots, loadMapLib: async () => ready() });
    await act(async () => fake.maps[0].fire("load"));
    const press = (code: number) =>
      container.querySelector<HTMLButtonElement>(`.dalila-map-zones button[data-zone="${code}"]`)!;
    await act(async () => press(1).click());
    await act(async () => press(2).click());
    const lotsData = () => (fake.maps[0].getSource("dalila-lots")!.data as { features: unknown[] });
    const fits = fake.maps[0].fitCalls.length;
    expect(press(2).getAttribute("aria-pressed")).toBe("true");
    await act(async () => late.resolve(zoneLots(1, [11, 12])));
    expect(press(1).getAttribute("aria-pressed")).toBe("false");
    expect(press(2).getAttribute("aria-pressed")).toBe("true");
    // the cache is drawn, but the view stays on the selected zone: no refit
    expect(fake.maps[0].fitCalls).toHaveLength(fits);
    // the cache is filled: picking zone 1 again does not call the loader
    await act(async () => press(1).click());
    expect(loadLots).toHaveBeenCalledTimes(2);
    expect(lotsData().features.length).toBeGreaterThan(0);
  });

  it("test_restart_clears_ranked_lots_and_refits_to_the_first_load_view", async () => {
    const loadLots = vi.fn(async (code: number) => zoneLots(code, code === 1 ? [11, 12, 13] : [21]));
    const seed = new Map<number, ZoneLotsResult>([[2, zoneLots(2, [21])]]);
    await mount({ loadLots, loadMapLib: async () => ready(), initialZoneLots: seed });
    await act(async () => fake.maps[0].fire("load"));
    const features = () =>
      (fake.maps[0].getSource("dalila-lots")!.data as { features: { properties: { zone_code: number } }[] }).features;
    const initialFits = fake.maps[0].fitCalls.length;
    const initialBounds = fake.maps[0].fitCalls[initialFits - 1]?.bounds;

    await rerender({ ranked: THREE, loadLots, loadMapLib: async () => ready(), initialZoneLots: seed });
    expect(features().filter((f) => f.properties.zone_code === 1)).toHaveLength(3);
    expect(fake.maps[0].fitCalls.length).toBeGreaterThan(initialFits);
    const rankedFits = fake.maps[0].fitCalls.length;

    await rerender({ ranked: [], loadLots, loadMapLib: async () => ready(), initialZoneLots: seed });
    expect(features().filter((f) => f.properties.zone_code === 1)).toHaveLength(0);
    // the lots of the zone list stay
    expect(features().filter((f) => f.properties.zone_code === 2)).toHaveLength(1);
    const calls = fake.maps[0].fitCalls;
    expect(calls.length).toBe(rankedFits + 1);
    expect(calls[calls.length - 1].bounds).toEqual(initialBounds);
  });
});
