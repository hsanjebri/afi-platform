import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import {
  allElements,
  bodyJson,
  FakeStyle,
  find,
  findAll,
  jsonResponse,
  loadWidget,
  type FetchImpl,
  type Loaded,
} from "./widget-fake-dom";

const ATTRS = { "data-key": "dlw_test_key", "data-api": "https://api.example.test/", "data-lang": "fr", "data-zone": "12" };

const ANSWER = {
  text: "Zone A has 3 recorded lots.",
  language: "fr",
  sources: [],
  follow_ups: [],
  provisional: true,
  answerer: "deterministic-v1",
};

function load(fetch?: FetchImpl, extra: Record<string, string> = {}): Loaded {
  return loadWidget({ attributes: { ...ATTRS, ...extra }, fetch });
}

async function ask(widget: Loaded, question: string): Promise<void> {
  const shadow = widget.shadow();
  find(shadow, "dw-input").value = question;
  find(shadow, "dw-form").dispatch("submit");
  await widget.settle();
}

describe("mounting", () => {
  it("appends one dalila-widget to body and nothing to head", () => {
    const widget = load();
    expect(widget.document.body.children.filter((c) => c.tagName === "dalila-widget")).toHaveLength(1);
    expect(widget.document.head.children).toHaveLength(0);
    expect(widget.shadow().attributes.get("mode")).toBe("closed");
  });

  it("a second load defines nothing twice and adds no second element", () => {
    const widget = load();
    widget.loadAgain();
    expect(widget.defines).toEqual(["dalila-widget"]);
    expect(widget.document.body.children.filter((c) => c.tagName === "dalila-widget")).toHaveLength(1);
    expect(widget.warnings).toHaveLength(0);
  });

  it("waits for DOMContentLoaded when the document is still loading", () => {
    const widget = loadWidget({ attributes: ATTRS, readyState: "loading" });
    expect(widget.document.body.children).toHaveLength(0);
    for (const listener of widget.document.listeners.get("DOMContentLoaded") ?? []) {
      listener({ type: "DOMContentLoaded", defaultPrevented: false, preventDefault() {} });
    }
    expect(widget.document.body.children).toHaveLength(1);
  });

  it("the only style element lives in the shadow root and starts with :host{all:initial", () => {
    const widget = load();
    const styles = allElements(widget.shadow()).filter((n) => n.tagName === "style");
    expect(styles).toHaveLength(1);
    expect(styles[0]?.textContent.startsWith(":host{all:initial")).toBe(true);
    expect(allElements(widget.document.body).filter((n) => n.tagName === "style")).toHaveLength(0);
  });

  it.each([
    ["data-key", { "data-api": "https://api.example.test" }],
    ["data-api", { "data-key": "dlw_test_key" }],
  ])("without %s nothing is rendered and one warning is logged", (_missing, attributes) => {
    const widget = loadWidget({ attributes });
    expect(widget.document.body.children).toHaveLength(0);
    expect(widget.warnings).toHaveLength(1);
    expect(widget.defines).toHaveLength(0);
  });
});

describe("context and language", () => {
  it("reads data-lang and data-zone as the initial context", () => {
    const widget = load();
    expect(widget.dalila.getContext()).toEqual({ zone: 12, lot: null, language: "fr" });
    expect(widget.dalila.version).toBeTruthy();
  });

  it("arabic sets rtl and lang=ar and Arabic labels; fr and en go back to ltr", () => {
    const widget = load();
    const panel = find(widget.shadow(), "dw-panel");
    const launcher = find(widget.shadow(), "dw-launcher");
    const frLabel = launcher.textContent;
    expect(panel.getAttribute("dir")).toBe("ltr");

    widget.dalila.setContext({ language: "ar" });
    expect(panel.getAttribute("dir")).toBe("rtl");
    expect(panel.getAttribute("lang")).toBe("ar");
    expect(launcher.textContent).not.toBe(frLabel);
    expect(launcher.textContent).toMatch(/[؀-ۿ]/);

    widget.dalila.setContext({ language: "en" });
    expect(panel.getAttribute("dir")).toBe("ltr");
    expect(panel.getAttribute("lang")).toBe("en");
    expect(launcher.textContent).toBe("Ask a question");

    widget.dalila.setContext({ language: "ar" });
    widget.dalila.setContext({ language: "fr" });
    expect(panel.getAttribute("dir")).toBe("ltr");
    expect(launcher.textContent).toBe(frLabel);
  });

  it("ignores invalid zone, lot and language field by field", () => {
    const widget = load();
    widget.dalila.setContext({ zone: 5, lot: 7, language: "en" });
    widget.dalila.setContext({ zone: 0, lot: -1, language: "de" });
    expect(widget.dalila.getContext()).toEqual({ zone: 5, lot: 7, language: "en" });
    widget.dalila.setContext({ zone: 1.5, lot: "3", language: 4 });
    expect(widget.dalila.getContext()).toEqual({ zone: 5, lot: 7, language: "en" });
    widget.dalila.setContext({ zone: 9, lot: "bad" });
    expect(widget.dalila.getContext()).toEqual({ zone: 9, lot: 7, language: "en" });
    widget.dalila.setContext({ zone: null });
    expect(widget.dalila.getContext()).toEqual({ zone: null, lot: 7, language: "en" });
    widget.dalila.setContext(null);
    widget.dalila.setContext({});
    expect(widget.dalila.getContext()).toEqual({ zone: null, lot: 7, language: "en" });
  });

  it("open and close toggle the panel", () => {
    const widget = load();
    const panel = find(widget.shadow(), "dw-panel");
    expect(panel.getAttribute("data-open")).toBe("false");
    widget.dalila.open();
    expect(panel.getAttribute("data-open")).toBe("true");
    widget.dalila.close();
    expect(panel.getAttribute("data-open")).toBe("false");
    find(widget.shadow(), "dw-launcher").dispatch("click");
    expect(panel.getAttribute("data-open")).toBe("true");
    panel.dispatch("keydown", { key: "Escape" });
    expect(panel.getAttribute("data-open")).toBe("false");
  });
});

describe("asking", () => {
  it("posts to <data-api>/dalila/widget/ask with credentials omit, the key header and the context", async () => {
    const widget = load(async () => jsonResponse(ANSWER));
    widget.dalila.setContext({ lot: 4, language: "en" });
    await ask(widget, "  how many lots?  ");
    expect(widget.calls).toHaveLength(1);
    const call = widget.calls[0]!;
    expect(call.url).toBe("https://api.example.test/dalila/widget/ask");
    expect(call.init.method).toBe("POST");
    expect(call.init.credentials).toBe("omit");
    expect(call.init.headers).toEqual({ "content-type": "application/json", "x-dalila-key": "dlw_test_key" });
    expect(JSON.parse(call.init.body as string)).toEqual({
      question: "how many lots?",
      context: { zone_code: 12, lot_id: 4, language: "en" },
    });
    expect(widget.timers.size).toBe(0);
  });

  it("renders answer text as text, never as elements", async () => {
    const hostile = "<img src=x onerror=alert(1)>";
    const widget = load(async () => jsonResponse({ ...ANSWER, text: hostile, follow_ups: [{ label: hostile, question: "q" }] }));
    await ask(widget, hostile);
    const shadow = widget.shadow();
    expect(allElements(shadow).filter((n) => n.tagName === "img")).toHaveLength(0);
    const texts = findAll(shadow, "dw-text");
    expect(texts[0]?.textContent).toBe(hostile);
    expect(find(shadow, "dw-user").textContent).toBe(hostile);
  });

  it("shows the provisional badge only for a provisional answer", async () => {
    let provisional = true;
    const widget = load(async () => jsonResponse({ ...ANSWER, provisional }));
    await ask(widget, "one");
    expect(findAll(widget.shadow(), "dw-badge")).toHaveLength(1);
    expect(find(widget.shadow(), "dw-badge").textContent).toBe("Réponse provisoire");
    provisional = false;
    await ask(widget, "two");
    expect(findAll(widget.shadow(), "dw-badge")).toHaveLength(1);
  });

  it("renders a row source and an aggregate source as text", async () => {
    const widget = load(async () =>
      jsonResponse({
        ...ANSWER,
        sources: [
          { kind: "row", table: "lots", column: "number", row: "42", data_version: "2026-01-01" },
          { kind: "aggregate", table: "lots", filter: "zone_code=12", count: 3, data_version: null },
        ],
      }),
    );
    await ask(widget, "lots");
    const items = findAll(widget.shadow(), "dw-source");
    expect(items.map((i) => i.textContent)).toEqual([
      "lots.number = 42 (2026-01-01)",
      "lots [zone_code=12]: 3",
    ]);
    expect(find(widget.shadow(), "dw-sources").children[0]?.textContent).toBe("Sources");
  });

  it("a follow-up click sends its question", async () => {
    let n = 0;
    const widget = load(async () =>
      jsonResponse(n++ === 0 ? { ...ANSWER, follow_ups: [{ label: "Distances", question: "distance to the port" }] } : ANSWER),
    );
    await ask(widget, "first");
    const button = find(widget.shadow(), "dw-followup");
    expect(button.textContent).toBe("Distances");
    button.dispatch("click");
    await widget.settle();
    expect(widget.calls).toHaveLength(2);
    expect(JSON.parse(widget.calls[1]!.init.body as string).question).toBe("distance to the port");
  });

  it("a question over 1000 characters is not sent; exactly 1000 is", async () => {
    const widget = load(async () => jsonResponse(ANSWER));
    await ask(widget, "x".repeat(1001));
    expect(widget.calls).toHaveLength(0);
    expect(find(widget.shadow(), "dw-error").textContent).toContain("trop longue");
    await ask(widget, "x".repeat(1000));
    expect(widget.calls).toHaveLength(1);
    expect(find(widget.shadow(), "dw-error").textContent).toBe("");
  });

  it("an empty question is not sent", async () => {
    const widget = load(async () => jsonResponse(ANSWER));
    await ask(widget, "   ");
    expect(widget.calls).toHaveLength(0);
  });

  it("429 shows the localized rate message, per language", async () => {
    const widget = load(async () => jsonResponse({ error: "rate_limited" }, 429));
    await ask(widget, "q");
    expect(find(widget.shadow(), "dw-error").textContent).toBe("Trop de questions, réessayez dans quelques instants.");
    widget.dalila.setContext({ language: "en" });
    await ask(widget, "q");
    expect(find(widget.shadow(), "dw-error").textContent).toBe("Too many questions, please retry shortly.");
    widget.dalila.setContext({ language: "ar" });
    await ask(widget, "q");
    expect(find(widget.shadow(), "dw-error").textContent).toMatch(/[؀-ۿ]/);
  });

  it("a network failure and an http error show the generic message", async () => {
    const widget = load(async () => {
      throw new Error("offline");
    });
    await ask(widget, "q");
    expect(find(widget.shadow(), "dw-error").textContent).toBe("Une erreur est survenue. Veuillez réessayer.");
    expect((find(widget.shadow(), "dw-send") as { disabled: boolean }).disabled).toBe(false);

    const failing = load(async () => jsonResponse({}, 401));
    await ask(failing, "q");
    expect(find(failing.shadow(), "dw-error").textContent).toBe("Une erreur est survenue. Veuillez réessayer.");
  });

  it("a synchronous fetch failure shows the generic message", async () => {
    const widget = load(() => {
      throw new Error("boom");
    });
    await ask(widget, "q");
    expect(find(widget.shadow(), "dw-error").textContent).toBe("Une erreur est survenue. Veuillez réessayer.");
  });

  it("the 15 s timeout aborts the request", async () => {
    const widget = load(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          (init.signal as AbortSignal).addEventListener("abort", () => reject(new Error("aborted")));
        }),
    );
    find(widget.shadow(), "dw-input").value = "slow";
    find(widget.shadow(), "dw-form").dispatch("submit");
    await widget.settle();
    expect(widget.timers.size).toBe(1);
    widget.fireTimers();
    await widget.settle();
    expect(find(widget.shadow(), "dw-error").textContent).toContain("erreur");
  });

  it("a malformed answer shows the generic message", async () => {
    const widget = load(async () => jsonResponse({ nope: true }));
    await ask(widget, "q");
    expect(find(widget.shadow(), "dw-error").textContent).toContain("erreur");
    expect(findAll(widget.shadow(), "dw-message").filter((m) => m.classes().includes("dw-bot"))).toHaveLength(0);
  });

  it("submit prevents the default form post", async () => {
    const widget = load(async () => jsonResponse(ANSWER));
    find(widget.shadow(), "dw-input").value = "q";
    const event = find(widget.shadow(), "dw-form").dispatch("submit");
    expect(event.defaultPrevented).toBe(true);
    await widget.settle();
  });
});

describe("host element", () => {
  const PINNED: Array<[string, string]> = [
    ["display", "block"],
    ["position", "fixed"],
    ["z-index", "2147483000"],
    ["top", "auto"],
    ["right", "16px"],
    ["bottom", "16px"],
    ["left", "auto"],
    ["width", "auto"],
    ["height", "auto"],
    ["visibility", "visible"],
  ];

  it("the stylesheet resets the inherited text properties on the widget root", () => {
    const css = allElements(load().shadow()).filter((n) => n.tagName === "style")[0]!.textContent;
    const rule = css.slice(css.indexOf(".dw-root{"), css.indexOf("}", css.indexOf(".dw-root{")));
    for (const piece of ["all:initial", "letter-spacing:normal", "word-spacing:normal", "text-transform:none", "text-align:start", "white-space:normal", "line-height:", "font-family:", "font-size:", "font-style:", "font-weight:", "color:", "direction:"]) {
      expect(rule).toContain(piece);
    }
  });

  it("the host pins letter and word spacing against the page", () => {
    const widget = load();
    const host = widget.host();
    host.style.setProperty("letter-spacing", "6px");
    host.style.setProperty("word-spacing", "9px");
    widget.flushObservers();
    for (const [name, value] of [["letter-spacing", "normal"], ["word-spacing", "normal"]]) {
      expect(host.style.getPropertyValue(name!)).toBe(value);
      expect(host.style.getPropertyPriority(name!)).toBe("important");
    }
  });

  it("host_style_restored_after_page_changes_it", () => {
    const widget = load();
    const host = widget.host();
    for (const [name, value] of PINNED) {
      expect(host.style.getPropertyValue(name)).toBe(value);
      expect(host.style.getPropertyPriority(name)).toBe("important");
    }

    host.style.setProperty("display", "none");
    host.style.setProperty("visibility", "hidden", "important");
    host.style.setProperty("color", "red");
    widget.flushObservers();

    expect(host.style.getPropertyValue("display")).toBe("block");
    expect(host.style.getPropertyPriority("display")).toBe("important");
    expect(host.style.getPropertyValue("visibility")).toBe("visible");
    expect(host.style.getPropertyPriority("visibility")).toBe("important");
    expect(host.style.getPropertyValue("color")).toBe("red");
    expect(host.style.getPropertyPriority("color")).toBe("");
  });

  it("re-applies a changed priority only, and writes nothing when nothing differs", () => {
    const widget = load();
    const host = widget.host();
    host.style.setProperty("position", "fixed", "");
    widget.flushObservers();
    expect(host.style.getPropertyPriority("position")).toBe("important");

    widget.flushObservers(); // the write above queued a record
    const before = host.style.writes;
    widget.flushObservers();
    widget.flushObservers();
    expect(host.style.writes).toBe(before);
  });

  it("leaves unpinned properties alone and writes only the differing ones", () => {
    const widget = load();
    const host = widget.host();
    widget.flushObservers();
    const before = host.style.writes;
    host.style.setProperty("margin", "9px");
    widget.flushObservers();
    expect(host.style.writes).toBe(before + 1);
    expect(host.style.getPropertyValue("margin")).toBe("9px");
  });

  it("mirrors the corner to the left for Arabic, with longhands only", () => {
    const widget = load();
    const style = widget.host().style;
    widget.dalila.setContext({ language: "ar" });
    expect([style.getPropertyValue("right"), style.getPropertyValue("left")]).toEqual(["auto", "16px"]);
    expect(style.getPropertyPriority("left")).toBe("important");
    widget.dalila.setContext({ language: "en" });
    expect([style.getPropertyValue("right"), style.getPropertyValue("left")]).toEqual(["16px", "auto"]);
    expect([...style.props.keys()]).not.toContain("inset");
  });

  it("converges with no further write when the browser normalizes values", () => {
    const widget = load();
    const host = widget.host();
    FakeStyle.normalize = (_name, value) => value.replace(/(\d+)\.0px/g, "$1px").trim().toLowerCase();
    host.style.setProperty("right", "16.0px", "important"); // the page writes an equivalent form
    host.style.setProperty("display", " NONE ");
    widget.flushObservers();
    expect(host.style.getPropertyValue("display")).toBe("block");
    expect(host.style.getPropertyValue("right")).toBe("16px");
    widget.flushObservers(); // delivers the records of the script's own writes
    const before = host.style.writes;
    widget.flushObservers();
    widget.flushObservers();
    expect(host.style.writes).toBe(before);
  });
});

describe("script hygiene", () => {
  it("defines every internal class name", async () => {
    const widget = load(async () =>
      jsonResponse({
        ...ANSWER,
        sources: [{ kind: "row", table: "t", column: "c", row: "1", data_version: null }],
        follow_ups: [{ label: "l", question: "q" }],
      }),
    );
    await ask(widget, "x");
    widget.shadow(); // built
    const present = new Set(allElements(widget.shadow()).flatMap((n) => n.classes()));
    for (const name of ["dw-launcher", "dw-panel", "dw-messages", "dw-message", "dw-badge", "dw-sources", "dw-followups", "dw-form", "dw-input", "dw-send", "dw-error"]) {
      expect(present.has(name), name).toBe(true);
    }
  });
});

const CONVERSATION = "0123456789abcdef0123456789abcdef";

describe("conversation memory", () => {
  it("sends the conversation id of answer 1 with question 2, and none with question 1", async () => {
    const widget = load(async () => jsonResponse({ ...ANSWER, conversation_id: CONVERSATION }));
    await ask(widget, "first");
    await ask(widget, "second");
    expect(bodyJson(widget.calls[0]!)).not.toHaveProperty("conversation_id");
    expect(bodyJson(widget.calls[1]!).conversation_id).toBe(CONVERSATION);
    expect(findAll(widget.shadow(), "dw-user").map((m) => m.textContent)).toEqual(["first", "second"]);
    expect(findAll(widget.shadow(), "dw-bot")).toHaveLength(2);
  });

  it("keeps working against an answer without conversation_id", async () => {
    const widget = load(async () => jsonResponse(ANSWER));
    await ask(widget, "first");
    await ask(widget, "second");
    expect(bodyJson(widget.calls[1]!)).not.toHaveProperty("conversation_id");
    expect(findAll(widget.shadow(), "dw-bot")).toHaveLength(2);
  });

  it("ignores a conversation id that is not 32 hex characters", async () => {
    const widget = load(async () => jsonResponse({ ...ANSWER, conversation_id: "<script>" }));
    await ask(widget, "first");
    await ask(widget, "second");
    expect(bodyJson(widget.calls[1]!)).not.toHaveProperty("conversation_id");
  });

  it("never writes the id to storage or cookies", () => {
    const source = readFileSync(new URL("../public/widget.js", import.meta.url), "utf8");
    expect(source).not.toMatch(/localStorage|sessionStorage|document\.cookie|indexedDB/);
  });
});

describe("citations", () => {
  const HOSTILE = "<img src=x onerror=alert(1)>";

  it("renders title, link and excerpt as text, never as elements", async () => {
    const widget = load(async () =>
      jsonResponse({
        ...ANSWER,
        citations: [
          { title: HOSTILE, url: "https://afi.example.test/page", excerpt: HOSTILE, label: "internal" },
          { title: "No link", url: null, excerpt: "verbatim", label: "contractual" },
        ],
      }),
    );
    await ask(widget, "q");
    const shadow = widget.shadow();
    expect(allElements(shadow).filter((n) => n.tagName === "img")).toHaveLength(0);
    const items = findAll(shadow, "dw-citation");
    expect(items).toHaveLength(2);
    expect(findAll(items[0]!, "dw-citation-title")[0]?.textContent).toBe(HOSTILE);
    expect(findAll(items[0]!, "dw-citation-excerpt")[0]?.textContent).toBe(HOSTILE);
    const link = allElements(items[0]!).find((n) => n.tagName === "a")!;
    expect(link.getAttribute("href")).toBe("https://afi.example.test/page");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    expect(allElements(items[1]!).filter((n) => n.tagName === "a")).toHaveLength(0);
  });

  it("does not make a link of a javascript: url", async () => {
    const widget = load(async () =>
      jsonResponse({ ...ANSWER, citations: [{ title: "t", url: "javascript:alert(1)", excerpt: "e", label: "internal" }] }),
    );
    await ask(widget, "q");
    expect(allElements(widget.shadow()).filter((n) => n.tagName === "a")).toHaveLength(0);
    expect(find(widget.shadow(), "dw-citation").textContent).toContain("t");
  });

  it("shows no citation block without citations and keeps the follow-up buttons", async () => {
    const widget = load(async () => jsonResponse({ ...ANSWER, follow_ups: [{ label: "Next", question: "q2" }] }));
    await ask(widget, "q");
    expect(findAll(widget.shadow(), "dw-citations")).toHaveLength(0);
    expect(findAll(widget.shadow(), "dw-followup")).toHaveLength(1);
  });
});

describe("voice", () => {
  const SPOKEN = { heard: "où sont les lots", answer: { ...ANSWER, conversation_id: CONVERSATION }, audio_b64: "QUJD", audio_mime: "audio/mpeg" };

  function voice(fetch?: FetchImpl, media: { deny?: boolean; denyName?: string; sampleRate?: number } = {}): Loaded {
    return loadWidget({ attributes: ATTRS, fetch, media });
  }
  function press(widget: Loaded): void {
    find(widget.shadow(), "dw-mic").dispatch("pointerdown");
  }
  async function release(widget: Loaded): Promise<void> {
    find(widget.shadow(), "dw-mic").dispatch("pointerup");
    await widget.settle();
  }
  async function consented(widget: Loaded): Promise<void> {
    press(widget);
    find(widget.shadow(), "dw-consent-accept").dispatch("click");
    await widget.settle();
  }
  async function talk(widget: Loaded, samples = [0.1, -0.1, 0.5, -0.5]): Promise<void> {
    press(widget);
    await widget.settle();
    widget.pushSamples(samples);
    await release(widget);
  }

  it("hides the mic and the consent panel without media support", () => {
    const widget = load();
    expect(findAll(widget.shadow(), "dw-mic")).toHaveLength(0);
    expect(findAll(widget.shadow(), "dw-consent")).toHaveLength(0);
    expect(findAll(widget.shadow(), "dw-input")).toHaveLength(1);
  });

  it("shows the mic when the browser can record", () => {
    const widget = voice();
    expect(findAll(widget.shadow(), "dw-mic")).toHaveLength(1);
    expect(find(widget.shadow(), "dw-consent").getAttribute("data-open")).toBe("false");
  });

  it("records nothing before consent: the first press opens the notice", async () => {
    const widget = voice(async () => jsonResponse(SPOKEN));
    press(widget);
    await widget.settle();
    expect(find(widget.shadow(), "dw-consent").getAttribute("data-open")).toBe("true");
    expect(find(widget.shadow(), "dw-consent").textContent).toContain("AFI");
    expect(widget.micRequests).toBe(0);
    expect(widget.calls).toHaveLength(0);
    press(widget); // still no consent
    expect(widget.micRequests).toBe(0);
  });

  it("a refusal records nothing and text still works", async () => {
    const widget = voice(async () => jsonResponse(ANSWER));
    press(widget);
    find(widget.shadow(), "dw-consent-decline").dispatch("click");
    expect(find(widget.shadow(), "dw-consent").getAttribute("data-open")).toBe("false");
    press(widget);
    expect(find(widget.shadow(), "dw-consent").getAttribute("data-open")).toBe("true");
    expect(widget.micRequests).toBe(0);
    await ask(widget, "typed");
    expect(widget.calls).toHaveLength(1);
    expect(widget.calls[0]!.url).toContain("/dalila/widget/ask");
  });

  it("after consent a press records, and the spoken request carries the four headers and a 16 kHz WAV", async () => {
    const widget = voice(async () => jsonResponse(SPOKEN), { sampleRate: 16000 });
    await consented(widget);
    expect(widget.micRequests).toBe(0); // accepting does not start a recording
    await talk(widget);
    expect(widget.micRequests).toBe(1);
    expect(widget.stoppedTracks).toBe(1);
    expect(widget.calls).toHaveLength(1);
    const call = widget.calls[0]!;
    expect(call.url.startsWith("https://api.example.test/dalila/widget/spoken")).toBe(true);
    expect(call.url).toContain("lang=fr");
    expect(call.init.method).toBe("POST");
    expect(call.init.credentials).toBe("omit");
    const headers = call.init.headers as Record<string, string>;
    expect(headers["content-type"]).toBe("audio/wav");
    expect(headers["x-dalila-key"]).toBe("dlw_test_key");
    expect(headers["x-voice-consent"]).toBe("v1");
    expect(headers["x-device-id"]).toMatch(/^[0-9a-f]{32}$/);
    const view = new DataView(call.init.body as ArrayBuffer);
    const tag = (at: number) => String.fromCharCode(...[0, 1, 2, 3].map((i) => view.getUint8(at + i)));
    expect([tag(0), tag(8), tag(36)]).toEqual(["RIFF", "WAVE", "data"]);
    expect(view.getUint16(22, true)).toBe(1);
    expect(view.getUint32(24, true)).toBe(16000);
    expect(view.getUint16(34, true)).toBe(16);
    expect(view.getUint32(40, true)).toBe(8); // four samples
  });

  it("downsamples a 48 kHz input to 16 kHz", async () => {
    const widget = voice(async () => jsonResponse(SPOKEN), { sampleRate: 48000 });
    await consented(widget);
    await talk(widget, new Array(480).fill(0.25));
    const view = new DataView(widget.calls[0]!.init.body as ArrayBuffer);
    expect(view.getUint32(24, true)).toBe(16000);
    expect(view.getUint32(40, true)).toBe(160 * 2);
  });

  it("shows what was heard as the visitor's message, then the answer, and plays the audio", async () => {
    const widget = voice(async () => jsonResponse(SPOKEN));
    await consented(widget);
    await talk(widget);
    expect(find(widget.shadow(), "dw-user").textContent).toBe("où sont les lots");
    expect(find(widget.shadow(), "dw-text").textContent).toBe(ANSWER.text);
    expect(widget.played).toEqual(["data:audio/mpeg;base64,QUJD"]);
  });

  it("answers without audio_b64 play nothing; a hostile mime is not played", async () => {
    const widget = voice(async () => jsonResponse({ ...SPOKEN, audio_b64: null, audio_mime: null }));
    await consented(widget);
    await talk(widget);
    expect(widget.played).toEqual([]);
    expect(find(widget.shadow(), "dw-text").textContent).toBe(ANSWER.text);

    const hostile = voice(async () => jsonResponse({ ...SPOKEN, audio_mime: 'audio/x"onerror=alert(1)' }));
    await consented(hostile);
    await talk(hostile);
    expect(hostile.played).toEqual([]);
  });

  it("keeps the same device id and the conversation id across spoken and typed turns", async () => {
    const widget = voice(async (url) => jsonResponse(url.includes("/spoken") ? SPOKEN : ANSWER));
    await consented(widget);
    await talk(widget);
    await talk(widget);
    const first = (widget.calls[0]!.init.headers as Record<string, string>)["x-device-id"];
    expect((widget.calls[1]!.init.headers as Record<string, string>)["x-device-id"]).toBe(first);
    expect(widget.calls[1]!.url).toContain(`conversation_id=${CONVERSATION}`);
    await ask(widget, "typed");
    expect(bodyJson(widget.calls[2]!).conversation_id).toBe(CONVERSATION);
  });

  it.each([428, 422, 503])("a %i shows the error and keeps the input working", async (status) => {
    const widget = voice(async (url) => (url.includes("/spoken") ? jsonResponse({ error: "x" }, status) : jsonResponse(ANSWER)));
    await consented(widget);
    await talk(widget);
    expect(find(widget.shadow(), "dw-error").textContent).toContain("voix");
    expect((find(widget.shadow(), "dw-send") as { disabled: boolean }).disabled).toBe(false);
    expect((find(widget.shadow(), "dw-mic") as { disabled: boolean }).disabled).toBe(false);
    await ask(widget, "typed");
    expect(find(widget.shadow(), "dw-error").textContent).toBe("");
    expect(findAll(widget.shadow(), "dw-bot")).toHaveLength(1);
  });

  it("a malformed spoken reply shows the error and adds no message", async () => {
    const widget = voice(async () => jsonResponse({ nope: true }));
    await consented(widget);
    await talk(widget);
    expect(find(widget.shadow(), "dw-error").textContent).toContain("voix");
    expect(findAll(widget.shadow(), "dw-message")).toHaveLength(0);
  });

  it("a blocked microphone shows the error and sends nothing", async () => {
    const widget = voice(async () => jsonResponse(SPOKEN), { deny: true });
    await consented(widget);
    press(widget);
    await widget.settle();
    expect(find(widget.shadow(), "dw-error").textContent).toContain("voix");
    expect(widget.calls).toHaveLength(0);
    expect(find(widget.shadow(), "dw-mic").getAttribute("data-recording")).toBe("false");
  });

  it("sends nothing when no sample was recorded", async () => {
    const widget = voice(async () => jsonResponse(SPOKEN));
    await consented(widget);
    press(widget);
    await widget.settle();
    await release(widget);
    expect(widget.calls).toHaveLength(0);
    expect(widget.stoppedTracks).toBe(1);
  });

  it("caps a turn at 30 s: the timer stops the recording and the clip is at most 30 s", async () => {
    const widget = voice(async () => jsonResponse(SPOKEN), { sampleRate: 16000 });
    await consented(widget);
    press(widget);
    await widget.settle();
    widget.pushSamples(new Array(31 * 16000).fill(0.1));
    expect(widget.timers.size).toBe(1);
    widget.fireTimers();
    await widget.settle();
    expect(widget.calls).toHaveLength(1);
    const view = new DataView(widget.calls[0]!.init.body as ArrayBuffer);
    expect(view.getUint32(40, true)).toBe(30 * 16000 * 2);
    expect(widget.stoppedTracks).toBe(1);
  });

  it("a press released before the microphone opens leaves nothing open", async () => {
    const widget = voice(async () => jsonResponse(SPOKEN));
    await consented(widget);
    press(widget);
    find(widget.shadow(), "dw-mic").dispatch("pointerup"); // before getUserMedia resolved
    await widget.settle();
    expect(widget.stoppedTracks).toBe(1);
    expect(widget.calls).toHaveLength(0);
  });

  it("the keyboard works as push to talk", async () => {
    const widget = voice(async () => jsonResponse(SPOKEN));
    await consented(widget);
    find(widget.shadow(), "dw-mic").dispatch("keydown", { key: " " });
    await widget.settle();
    widget.pushSamples([0.2, 0.2]);
    find(widget.shadow(), "dw-mic").dispatch("keyup", { key: " " });
    await widget.settle();
    expect(widget.calls).toHaveLength(1);
  });

  it("a rate limit on the spoken route shows the rate message", async () => {
    const widget = voice(async () => jsonResponse({}, 429));
    await consented(widget);
    await talk(widget);
    expect(find(widget.shadow(), "dw-error").textContent).toBe("Trop de questions, réessayez dans quelques instants.");
  });

  it("shows a hint right after consent", async () => {
    const widget = voice(async () => jsonResponse(SPOKEN));
    expect(find(widget.shadow(), "dw-hint").textContent).toBe("");
    await consented(widget);
    expect(find(widget.shadow(), "dw-hint").textContent).toBe("Maintenez le bouton pour parler");
    expect(find(widget.shadow(), "dw-error").textContent).toBe("");
  });

  it.each(["NotFoundError", "NotAllowedError", "NotReadableError"])("%s on the first press shows the unavailable message", async (denyName) => {
    const widget = voice(async () => jsonResponse(SPOKEN), { deny: true, denyName });
    await consented(widget);
    press(widget);
    await widget.settle();
    expect(find(widget.shadow(), "dw-error").textContent).toBe("La voix n'est pas disponible pour le moment ; écrivez votre question.");
    expect(find(widget.shadow(), "dw-hint").textContent).toBe("");
  });

  it("a 503 from the spoken route shows the unavailable message and typing keeps working", async () => {
    const widget = voice(async (url) => (url.includes("/spoken") ? jsonResponse({ error: "x" }, 503) : jsonResponse(ANSWER)));
    await consented(widget);
    await talk(widget);
    expect(find(widget.shadow(), "dw-error").textContent).toBe("La voix n'est pas disponible pour le moment ; écrivez votre question.");
    await ask(widget, "typed");
    expect(findAll(widget.shadow(), "dw-bot")).toHaveLength(1);
  });
});

describe("zone given by name", () => {
  it("sends zone_name for a zone name and nothing extra for an id", async () => {
    const widget = load(async () => jsonResponse(ANSWER));
    widget.dalila.setContext({ zone: "  Zone synthétique A " });
    expect(widget.dalila.getContext().zone).toBe("Zone synthétique A");
    await ask(widget, "Quels lots ?");
    expect(bodyJson(widget.calls[0]!).context).toEqual({
      zone_code: null, lot_id: null, language: "fr", zone_name: "Zone synthétique A",
    });
    widget.dalila.setContext({ zone: 12 });
    await ask(widget, "Et ici ?");
    expect(bodyJson(widget.calls[1]!).context).toEqual({ zone_code: 12, lot_id: null, language: "fr" });
  });

  it("ignores an empty or overlong zone name and keeps the zone it had", async () => {
    const widget = load(async () => jsonResponse(ANSWER));
    widget.dalila.setContext({ zone: "   " });
    widget.dalila.setContext({ zone: "x".repeat(101) });
    await ask(widget, "Quels lots ?");
    expect(bodyJson(widget.calls[0]!).context).toEqual({ zone_code: 12, lot_id: null, language: "fr" });
  });
});
