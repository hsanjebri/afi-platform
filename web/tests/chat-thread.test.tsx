import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { ChatThread } from "@/components/chat/chat-thread";
import { ChatComposer } from "@/components/chat/chat-composer";
import { appendTurn, resetTurns, shouldSendOnEnter, type ChatTurn } from "@/lib/chat";

// While `spy.on` is set, the thread's effect and ref are captured so the scroll call can be read without a DOM.
const spy = vi.hoisted(() => ({ on: false, effects: [] as Array<() => void>, scrollIntoView: undefined as unknown }));
vi.mock("react", async (importOriginal) => {
  const real = await importOriginal<typeof import("react")>();
  return {
    ...real,
    useEffect: (fn: () => void, deps?: unknown[]) => (spy.on ? void spy.effects.push(fn) : real.useEffect(fn, deps)),
    useRef: (initial?: unknown) => (spy.on ? { current: { scrollIntoView: spy.scrollIntoView } } : real.useRef(initial)),
  };
});

const labels = { you: "You", assistant: "Dalila", thinking: "Thinking" };
const turns: ChatTurn<string>[] = [
  { id: 1, you: "first question", reply: "first answer" },
  { id: 2, you: "second question", reply: "second answer" },
];
const render = (over: Partial<Parameters<typeof ChatThread<string>>[0]> = {}) =>
  renderToStaticMarkup(
    <ChatThread<string>
      turns={turns}
      renderAssistant={(t) => <p>{t.reply}</p>}
      thinking={false}
      welcome={<section>WELCOME</section>}
      labels={labels}
      {...over}
    />,
  );

describe("ChatThread", () => {
  it("shows the turns in order, you then assistant, with the legal assistant class names", () => {
    const html = render();
    const order = ["first question", "first answer", "second question", "second answer"].map((s) => html.indexOf(s));
    expect(order.every((i) => i >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
    for (const c of ["chat-thread", "chat-turn", "chat-msg-you", "chat-msg-assistant", "chat-avatar", "chat-msg-body", "chat-msg-who"]) {
      expect(html).toContain(c);
    }
    expect(html).toContain('<span class="chat-msg-who">Dalila</span>');
  });

  it("shows the thinking indicator and the pending question only while thinking", () => {
    expect(render({ thinking: false })).not.toContain("thinking-label");
    const html = render({ thinking: { you: "pending question", steps: "reading" } });
    expect(html).toContain("Thinking");
    expect(html).toContain("pending question");
    expect(html).toContain("reading");
    expect(html.indexOf("second answer")).toBeLessThan(html.indexOf("pending question"));
  });

  it("shows the welcome only when there are no turns and nothing is pending", () => {
    expect(render({ turns: [] })).toContain("WELCOME");
    expect(render()).not.toContain("WELCOME");
    expect(render({ turns: [], thinking: true })).not.toContain("WELCOME");
  });

  it("shows no visitor bubble for a turn without a question", () => {
    const html = render({ turns: [{ id: 3, you: "", reply: "answer alone" }] });
    expect(html).toContain("answer alone");
    expect(html).not.toContain("chat-msg-you");
    expect(render()).toContain("chat-msg-you");
  });

  it("scrolls the end of the thread into view with block nearest, so a panel does not move the page", () => {
    const scroll = vi.fn();
    spy.on = true;
    spy.effects = [];
    spy.scrollIntoView = scroll;
    try {
      render();
      spy.effects.forEach((run) => run());
    } finally {
      spy.on = false;
    }
    expect(scroll).toHaveBeenCalledTimes(1);
    expect(scroll).toHaveBeenCalledWith({ behavior: "smooth", block: "nearest" });
  });

  it("puts the className on the root next to chat-thread", () => {
    expect(render({ className: "dalila-thread" })).toMatch(/^<div class="chat-thread dalila-thread"/);
    expect(render()).toMatch(/^<div class="chat-thread" aria-live="polite"/);
  });
});

describe("ChatComposer", () => {
  const html = renderToStaticMarkup(
    <ChatComposer
      className="dalila-composer"
      name="question"
      maxLength={500}
      placeholder="Ask"
      hidden={{ locale: "fr", conversation_id: "c1" }}
      tools={<span>TOOLS</span>}
      voice={<span>VOICE</span>}
      labels={{ send: "Send", input: "Question" }}
      disabled={false}
      action={() => {}}
    />,
  );

  it("keeps the composer markup: class, hidden fields in order, textarea, tools, send", () => {
    expect(html).toMatch(/^<form class="chat-composer dalila-composer"/);
    expect(html.indexOf('name="locale"')).toBeLessThan(html.indexOf('name="conversation_id"'));
    expect(html).toContain('<textarea id=');
    expect(html).toContain('maxLength="500"');
    expect(html).toContain('name="question"');
    expect(html.indexOf("TOOLS")).toBeLessThan(html.indexOf("VOICE"));
    expect(html).toContain('class="chat-send"');
    expect(html).toContain('aria-label="Send"');
  });

  it("disables the send button when disabled", () => {
    const off = renderToStaticMarkup(
      <ChatComposer name="q" maxLength={5} placeholder="" hidden={{}} labels={{ send: "S", input: "Q" }} disabled action={() => {}} />,
    );
    expect(off).toMatch(/<button type="submit" class="chat-send" disabled=""/);
  });
});

describe("Enter-to-send", () => {
  it("Enter sends, Shift+Enter and composition do not", () => {
    expect(shouldSendOnEnter({ key: "Enter", shiftKey: false })).toBe(true);
    expect(shouldSendOnEnter({ key: "Enter", shiftKey: true })).toBe(false);
    expect(shouldSendOnEnter({ key: "Enter", shiftKey: false, isComposing: true })).toBe(false);
    expect(shouldSendOnEnter({ key: "a", shiftKey: false })).toBe(false);
  });
});

describe("appendTurn and resetTurns", () => {
  it("append adds at the end with the next id and does not mutate", () => {
    const before: ChatTurn<string>[] = [];
    const one = appendTurn(before, "q1", "a1");
    const two = appendTurn(one, "q2", null);
    expect(before).toEqual([]);
    expect(two).toEqual([
      { id: 1, you: "q1", reply: "a1" },
      { id: 2, you: "q2", reply: null },
    ]);
  });
  it("reset empties the thread", () => {
    expect(resetTurns<string>()).toEqual([]);
  });
});
