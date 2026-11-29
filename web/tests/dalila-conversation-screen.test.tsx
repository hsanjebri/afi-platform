import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/app/[locale]/(dalila)/dalila/actions", () => ({
  converse: vi.fn(),
  resume: vi.fn(),
  INITIAL_TURN: { reply: null, error: null, text: "" },
}));

import { Conversation } from "@/components/dalila/conversation";
import { resumeKept } from "@/components/dalila/resume";
import type { AppLocale } from "@/i18n/routing";
import {
  CONVERSATION_STORAGE_KEY,
  DEVICE_STORAGE_KEY,
  type Reply,
} from "@/lib/dalila-conversation";
import { intlLocale } from "@/lib/format";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const catalogues = { fr, ar } as const;
const DEVICE = "device-0123456789ab";
const KEPT = "0123456789abcdef0123456789abcdef";

const REPLY: Reply = {
  conversation_id: KEPT,
  step: "area",
  text: fr.dalila.conversation.areaLabel,
  language: "fr",
  tags: [],
  choices: [{ key: "flow:restart", labels: { fr: "Recommencer", ar: "البدء من جديد", en: "Restart", de: "Neu beginnen", tr: "Yeniden başla" }, value: null }],
  ranked: [],
  candidates: null,
  outcome: "question",
  model_written: false,
  grounding_problems: [],
  simulated: false,
};

function storage(initial: Record<string, string> = {}) {
  const store = new Map(Object.entries(initial));
  return {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => void store.set(key, value),
    removeItem: (key: string) => void store.delete(key),
  };
}

function render(locale: AppLocale, initialReply: Reply | null = null): string {
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={intlLocale(locale)} messages={catalogues[locale] as never}>
      <Conversation locale={locale} initialReply={initialReply} />
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("the Dalila conversation screen", () => {
  it("a kept conversation is resumed, not restarted", async () => {
    const kept = storage({ [DEVICE_STORAGE_KEY]: DEVICE, [CONVERSATION_STORAGE_KEY]: KEPT });
    const action = vi.fn(async (_form: FormData) => ({ reply: REPLY }));
    const reply = await resumeKept({ storage: kept, deviceId: DEVICE, language: "fr", action });
    expect(action).toHaveBeenCalledTimes(1);
    const form = action.mock.calls[0][0];
    expect(form.get("conversation_id")).toBe(KEPT);
    expect(form.get("device_id")).toBe(DEVICE);
    expect(form.get("choice")).toBeNull();      // no flow:restart, the Start path is not taken
    expect(reply).toEqual(REPLY);
  });

  it("offers a free-text box at every step, not only at the area step", () => {
    for (const step of ["governorate", "zone", "ranked"] as const) {
      const html = render("fr", { ...REPLY, step });
      expect(html).toContain('name="text"');
      expect(html).toContain(fr.dalila.conversation.askLabel);
    }
    expect(render("fr", REPLY)).toContain(fr.dalila.conversation.areaLabel);
  });

  it("shows the citations of the reply and keeps the voice button", () => {
    const reply: Reply = {
      ...REPLY, step: "zone", outcome: "answered", route: "knowledge",
      citations: [{ document: "Guide", page: 4, quote: "Le dossier comprend la demande.", rule_kind: "internal", version: "2026-01", stale: false }],
    };
    const html = render("fr", reply);
    expect(html).toContain("Le dossier comprend la demande.");
    expect(html).toContain(fr.dalila.conversation.ruleKinds.internal);
    expect(html).toContain("dalila-voice");
  });

  it("an /ar screen posts language=ar", async () => {
    expect(render("ar")).toContain('<input type="hidden" name="language" value="ar"/>');
    const kept = storage({ [DEVICE_STORAGE_KEY]: DEVICE, [CONVERSATION_STORAGE_KEY]: KEPT });
    const action = vi.fn(async (_form: FormData) => ({ reply: REPLY }));
    await resumeKept({ storage: kept, deviceId: DEVICE, language: "ar", action });
    const form = action.mock.calls[0][0];
    expect(form.get("language")).toBe("ar");
  });

  it("a failed resume gives no reply, so the screen shows its Start button", async () => {
    const kept = storage({ [DEVICE_STORAGE_KEY]: DEVICE, [CONVERSATION_STORAGE_KEY]: KEPT });
    const action = vi.fn(async (_form: FormData) => ({ reply: null }));
    expect(await resumeKept({ storage: kept, deviceId: DEVICE, language: "fr", action })).toBeNull();
  });

  it("keeps the new id when the API replaced an expired conversation", async () => {
    const kept = storage({ [DEVICE_STORAGE_KEY]: DEVICE, [CONVERSATION_STORAGE_KEY]: KEPT });
    const fresh = { ...REPLY, conversation_id: "fedcba9876543210fedcba9876543210" };
    await resumeKept({ storage: kept, deviceId: DEVICE, language: "fr", action: async () => ({ reply: fresh }) });
    expect(kept.getItem(CONVERSATION_STORAGE_KEY)).toBe(fresh.conversation_id);
  });
});
