import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/api", () => ({ apiPost: vi.fn(), apiPostNoContent: vi.fn() }));

describe("the language the legal action sends", () => {
  beforeEach(() => {
    vi.resetModules();
    vi.clearAllMocks();
  });

  async function languageFor(locale: string): Promise<unknown> {
    const api = vi.mocked(await import("@/lib/api"));
    const { ask } = await import("@/app/[locale]/(rassed)/rassed/legal/actions");
    api.apiPost.mockResolvedValue({ ok: false, status: 503 });
    const f = new FormData();
    f.set("question", "Que dit l'article 5 ?");
    f.set("locale", locale);
    await ask({ answer: null, error: null, question: "", conversationId: null }, f);
    return (api.apiPost.mock.calls[0][1] as Record<string, unknown>).language;
  }

  it.each(["de", "tr"])("%s sends fr", async (l) => expect(await languageFor(l)).toBe("fr"));
  it("en sends en", async () => expect(await languageFor("en")).toBe("en"));
  it("ar sends ar", async () => expect(await languageFor("ar")).toBe("ar"));
  it("an unknown locale sends fr", async () => expect(await languageFor("xx")).toBe("fr"));
});
