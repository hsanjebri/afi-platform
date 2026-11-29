// @vitest-environment happy-dom
import { NextIntlClientProvider } from "next-intl";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/app/[locale]/(dalila)/dalila/actions", () => ({
  converse: vi.fn(),
  converseSpoken: vi.fn(),
  resume: vi.fn(),
}));

import { converse } from "@/app/[locale]/(dalila)/dalila/actions";
import { Conversation } from "@/components/dalila/conversation";
import type { RankedLot, Reply } from "@/lib/dalila-conversation";
import { intlLocale } from "@/lib/format";
import fr from "@/messages/fr.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const KEPT = "0123456789abcdef0123456789abcdef";

function lot(rank: number, lotId: number): RankedLot {
  return {
    rank,
    lot_id: lotId,
    zone_code: lotId,
    zone_name_fr: `Zone ${lotId}`,
    zone_name_ar: null,
    area: 1000 + lotId,
    score: "8",
    max_score: "10",
  };
}

function reply(ranked: RankedLot[], step: Reply["step"] = "area"): Reply {
  return {
    conversation_id: KEPT,
    language: "fr",
    step,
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

const FIRST = [lot(1, 11), lot(2, 12), lot(3, 13)];
const SECOND = [lot(1, 21), lot(2, 22), lot(3, 23)];

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  vi.clearAllMocks();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

function mount(initialReply: Reply | null, onRankedChange?: (ranked: RankedLot[]) => void) {
  act(() => {
    root.render(
      <NextIntlClientProvider locale={intlLocale("fr")} messages={fr as never}>
        <Conversation locale="fr" initialReply={initialReply} onRankedChange={onRankedChange} />
      </NextIntlClientProvider>,
    );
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

describe("the conversation reports its ranked lots", () => {
  it("test_initial_reply_reports_its_ranked_lots", () => {
    const spy = vi.fn();
    mount(reply(FIRST), spy);
    expect(spy).toHaveBeenCalledWith(FIRST);
    expect(spy.mock.calls.at(-1)![0].map((l: RankedLot) => l.lot_id)).toEqual([11, 12, 13]);
  });

  it("test_no_reply_reports_empty", () => {
    const spy = vi.fn();
    mount(null, spy);
    expect(spy).toHaveBeenLastCalledWith([]);
  });

  it("test_submitted_turn_reports_new_ranked_lots", async () => {
    const spy = vi.fn();
    vi.mocked(converse).mockResolvedValueOnce({ reply: reply(FIRST), error: null, text: "" });
    mount(reply([]), spy);
    expect(spy).toHaveBeenLastCalledWith([]);

    await submitArea("1200");
    expect(converse).toHaveBeenCalledTimes(1);
    expect(spy.mock.calls.at(-1)![0]).toEqual(FIRST);

    const before = spy.mock.calls.length;
    vi.mocked(converse).mockResolvedValueOnce({ reply: reply(SECOND), error: null, text: "" });
    await submitArea("1500");
    expect(converse).toHaveBeenCalledTimes(2);
    expect(spy.mock.calls.length).toBeGreaterThan(before);
    expect(spy.mock.calls.at(-1)![0]).toEqual(SECOND);
  });

  it("test_without_callback_renders_as_before", () => {
    mount(reply(FIRST));
    expect(container.querySelectorAll(".ranked-card")).toHaveLength(3);
  });
});
