import { beforeAll, describe, expect, it, vi } from "vitest";
import { PARTIAL_NAMESPACES, type Messages } from "@/i18n/messages";
import fr from "../messages/fr.json";
import ar from "../messages/ar.json";
import en from "../messages/en.json";
import de from "../messages/de.json";
import tr from "../messages/tr.json";

type Config = { locale: string; messages: Messages };
type Callback = (params: { locale?: string; requestLocale?: Promise<string | undefined> }) => Promise<Config>;

const captured = vi.hoisted(() => ({ callback: null as unknown }));

vi.mock("next-intl/server", () => ({
  getRequestConfig: (callback: unknown) => {
    captured.callback = callback;
    return callback;
  },
}));
vi.mock("next/root-params", () => ({ locale: async () => undefined }));

let run: Callback;
beforeAll(async () => {
  await import("@/i18n/request");
  run = captured.callback as Callback;
});

const request = (locale: string) => run({ requestLocale: Promise.resolve(locale), locale });
const get = (tree: unknown, path: string): unknown =>
  path.split(".").reduce<unknown>((node, key) => (node as Record<string, unknown> | undefined)?.[key], tree);

describe("i18n request config", () => {
  it("test_request_fr_and_ar_load_their_own_catalogue", async () => {
    expect((await request("fr")).messages).toEqual(fr);
    expect((await request("ar")).messages).toEqual(ar);
  });

  it.each([
    ["en", en],
    ["de", de],
    ["tr", tr],
  ])("test_request_%s_merges_french_with_its_own_file", async (code, own) => {
    const config = await request(code);
    expect(config.locale).toBe(code);
    const outside = Object.keys(fr).find((k) => !(PARTIAL_NAMESPACES as readonly string[]).includes(k));
    expect(outside, "fr has a namespace outside PARTIAL_NAMESPACES").toBeDefined();
    expect(config.messages[outside as string]).toEqual((fr as Messages)[outside as string]);
    expect(get(config.messages, "dalila.map.legendTitle")).toBe(get(own, "dalila.map.legendTitle"));
    expect(get(config.messages, "dalila.map.legendTitle")).not.toBe(get(fr, "dalila.map.legendTitle"));
  });

  it("test_request_unknown_locale_falls_back_to_default", async () => {
    const config = await request("xx");
    expect(config.locale).toBe("fr");
    expect(config.messages).toEqual(fr);
  });
});
