// @vitest-environment happy-dom
import { NextIntlClientProvider } from "next-intl";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/app/[locale]/(dalila)/dalila/assistant-actions", () => ({
  askAssistant: vi.fn(),
  askAssistantSpoken: vi.fn(),
  forgetAssistant: vi.fn(),
}));

import { askAssistant } from "@/app/[locale]/(dalila)/dalila/assistant-actions";
import { DalilaAssistantChat, type DalilaAssistantLabels } from "@/components/dalila/assistant-chat";
import type { AssistantReply } from "@/lib/dalila-assistant";
import fr from "@/messages/fr.json";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const CID = "0123456789abcdef0123456789abcdef";
const A = fr.dalila.assistant;

const LABELS: DalilaAssistantLabels = {
  title: A.title,
  placeholder: A.placeholder,
  send: A.send,
  counter: A.counter,
  input: A.input,
  you: A.you,
  assistant: A.assistant,
  thinking: A.thinking,
  welcome: A.welcome,
  suggestions: [],
  caption: A.caption,
  ranked: A.ranked,
  citations: { title: "Sources", label: A.citations.label },
  study: A.study,
  newConversation: A.newConversation,
  heard: A.heard,
  humansDecide: A.humansDecide,
  choices: A.choices,
  simulated: A.simulated,
  errors: A.errors as DalilaAssistantLabels["errors"],
  lengthLimit: A.lengthLimit,
};

function answer(text: string): AssistantReply {
  return {
    conversation_id: CID,
    route: "knowledge",
    outcome: "code_answer",
    text,
    language: "fr",
    script: "latin",
    model_written: false,
    grounding_problems: [],
    blocks: [],
    citations: [],
    guided: null,
    choices: [],
    focus: { zone_code: null, lot_ids: [] },
    study: null,
    simulated: false,
  };
}

describe("assistant chat in a browser", () => {
  let container: HTMLDivElement;
  let root: Root;

  const box = () => container.querySelector<HTMLTextAreaElement>("textarea")!;
  const send = () => container.querySelector<HTMLButtonElement>(".chat-send")!;
  async function type(text: string) {
    await act(async () => {
      // React tracks the value: set it through the prototype so the change is seen like a keystroke
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(box(), text);
      box().dispatchEvent(new Event("input", { bubbles: true }));
    });
  }
  async function mount() {
    await act(async () => {
      root.render(
        <NextIntlClientProvider locale="fr" messages={fr as never}>
          <DalilaAssistantChat locale="fr" labels={LABELS} voice={false} />
        </NextIntlClientProvider>,
      );
    });
  }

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

  it("test_a_rate_limited_turn_stays_in_the_history_and_the_text_stays_in_the_box", async () => {
    vi.mocked(askAssistant).mockResolvedValueOnce({ reply: null, error: "rate_limited", text: "ma question" });
    await mount();
    await type("ma question");
    await act(async () => send().click());
    expect(container.querySelector(".chat-thread")!.textContent).toContain(LABELS.errors.rate_limited);
    expect(container.querySelector(".chat-thread")!.textContent).toContain("ma question");
    expect(box().value).toBe("ma question");
    // a later good turn does not remove the error line
    vi.mocked(askAssistant).mockResolvedValueOnce({ reply: answer("Bonne réponse"), error: null, text: "" });
    await act(async () => send().click());
    const thread = container.querySelector(".chat-thread")!.textContent!;
    expect(thread).toContain(LABELS.errors.rate_limited);
    expect(thread).toContain("Bonne réponse");
  });

  it("test_a_second_send_while_a_turn_is_pending_keeps_its_text_in_the_box", async () => {
    let finish: (v: { reply: AssistantReply; error: null; text: string }) => void = () => {};
    vi.mocked(askAssistant).mockImplementationOnce(() => new Promise((r) => (finish = r)));
    await mount();
    await type("première");
    await act(async () => send().click());
    expect(send().disabled).toBe(true);
    await type("seconde");
    const form = container.querySelector("form.chat-composer")!;
    vi.useFakeTimers();
    await act(async () => {
      form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
      await vi.advanceTimersByTimeAsync(10);
    });
    vi.useRealTimers();
    expect(askAssistant).toHaveBeenCalledTimes(1);
    expect(box().value).toBe("seconde");
    await act(async () => finish({ reply: answer("ok"), error: null, text: "" }));
  });

  it("test_the_length_limit_is_announced_instead_of_cutting_silently", async () => {
    await mount();
    expect(container.querySelector(".dalila-chat-limit")).toBeNull();
    await type("x".repeat(499));
    expect(container.querySelector(".dalila-chat-limit")).toBeNull();
    await type("x".repeat(500));
    expect(container.querySelector(".dalila-chat-limit")!.textContent).toBe(LABELS.lengthLimit);
    expect(container.querySelector(".chat-count")!.textContent).toBe("500 / 500");
  });

  it("test_a_refused_501_character_text_shows_a_length_message", async () => {
    const long = "y".repeat(501);
    vi.mocked(askAssistant).mockResolvedValueOnce({ reply: null, error: "invalid", text: long });
    await mount();
    box().removeAttribute("maxlength"); // as a script or a paste past the limit would
    await type(long);
    await act(async () => send().click());
    const alert = container.querySelector(".chat-thread [role=alert]")!;
    expect(alert.textContent).toBe(LABELS.errors.length);
  });

  it("test_a_short_refused_text_is_still_the_generic_invalid_message", async () => {
    vi.mocked(askAssistant).mockResolvedValueOnce({ reply: null, error: "invalid", text: "court" });
    await mount();
    await type("court");
    await act(async () => send().click());
    expect(container.querySelector(".chat-thread [role=alert]")!.textContent).toBe(LABELS.errors.invalid);
  });
});

describe("assistant chat microphone", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    sessionStorage.setItem("afi_voice_consent", "granted");
  });
  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    vi.unstubAllGlobals();
  });

  async function pressAndRelease(button: HTMLElement) {
    await act(async () => {
      button.dispatchEvent(new Event("pointerdown", { bubbles: true }));
      await Promise.resolve();
    });
    await act(async () => {
      button.dispatchEvent(new Event("pointerup", { bubbles: true }));
      await Promise.resolve();
    });
  }

  it("test_a_missing_input_device_shows_micro_indisponible_and_throws_nothing", async () => {
    const getUserMedia = vi.fn().mockRejectedValue(Object.assign(new Error("Requested device not found"), { name: "NotFoundError" }));
    vi.stubGlobal("navigator", { ...navigator, mediaDevices: { getUserMedia } });
    const unhandled = vi.fn();
    process.on("unhandledRejection", unhandled);
    await act(async () => {
      root.render(
        <NextIntlClientProvider locale="fr" messages={fr as never}>
          <DalilaAssistantChat locale="fr" labels={LABELS} />
        </NextIntlClientProvider>,
      );
    });
    const mic = container.querySelector<HTMLElement>(".vmic-btn")!;
    await pressAndRelease(mic);
    await act(async () => {
      await new Promise((r) => setTimeout(r, 0));
    });
    process.off("unhandledRejection", unhandled);
    expect(getUserMedia).toHaveBeenCalled();
    expect(unhandled).not.toHaveBeenCalled();
    expect(container.querySelector(".chat-thread [role=alert]")!.textContent).toBe(LABELS.errors.mic_unavailable);
  });
});
