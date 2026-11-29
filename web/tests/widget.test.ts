import { describe, expect, it } from "vitest";
import {
  allElements,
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
