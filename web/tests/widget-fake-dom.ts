// A minimal DOM, just the subset public/widget.js uses (see the widget plan), so the widget can be
// tested without a DOM library. It cannot prove the browser's style cascade.
import { readFileSync } from "node:fs";
import vm from "node:vm";

export type FakeEvent = {
  type: string;
  key?: string;
  defaultPrevented: boolean;
  preventDefault(): void;
};
type Listener = (event: FakeEvent) => void;
type MutationCallback = (records: unknown[], observer: FakeMutationObserver) => void;

export class FakeMutationObserver {
  static all: FakeMutationObserver[] = [];
  target: FakeElement | null = null;
  filter: string[] = [];
  pending: unknown[] = [];
  constructor(readonly callback: MutationCallback) {
    FakeMutationObserver.all.push(this);
  }
  observe(target: FakeElement, options: { attributes?: boolean; attributeFilter?: string[] }): void {
    this.target = target;
    this.filter = options.attributeFilter ?? [];
  }
  disconnect(): void {
    this.target = null;
  }
}

export class FakeStyle {
  props = new Map<string, { value: string; priority: string }>();
  writes = 0;
  /** Test hook: how this "browser" normalizes a value on write. */
  static normalize: (name: string, value: string) => string = (_name, value) => value;
  constructor(private readonly owner: FakeElement) {}
  setProperty(name: string, value: string, priority = ""): void {
    this.writes += 1;
    this.props.set(name, { value: FakeStyle.normalize(name, value), priority });
    for (const observer of FakeMutationObserver.all) {
      if (observer.target === this.owner && observer.filter.includes("style")) observer.pending.push({ attributeName: "style" });
    }
  }
  getPropertyValue(name: string): string {
    return this.props.get(name)?.value ?? "";
  }
  getPropertyPriority(name: string): string {
    return this.props.get(name)?.priority ?? "";
  }
}

export class FakeElement {
  tagName = "";
  children: FakeElement[] = [];
  parent: FakeElement | null = null;
  attributes = new Map<string, string>();
  listeners = new Map<string, Listener[]>();
  style = new FakeStyle(this);
  value = "";
  disabled = false;
  scrollTop = 0;
  scrollHeight = 0;
  isDocumentRoot = false;
  shadow: FakeElement | null = null;
  private text = "";
  constructor(tag = "") {
    this.tagName = tag;
  }
  get textContent(): string {
    return this.text + this.children.map((child) => child.textContent).join("");
  }
  set textContent(value: string) {
    this.children = [];
    this.text = String(value);
  }
  get isConnected(): boolean {
    let node: FakeElement | null = this;
    while (node) {
      if (node.isDocumentRoot) return true;
      node = node.parent;
    }
    return false;
  }
  setAttribute(name: string, value: string): void {
    this.attributes.set(name, String(value));
  }
  getAttribute(name: string): string | null {
    return this.attributes.get(name) ?? null;
  }
  appendChild(child: FakeElement): FakeElement {
    child.parent = this;
    this.children.push(child);
    const connected = (child as unknown as { connectedCallback?: () => void }).connectedCallback;
    if (child.isConnected && typeof connected === "function") connected.call(child);
    return child;
  }
  replaceChildren(...nodes: FakeElement[]): void {
    this.children = [];
    this.text = "";
    for (const node of nodes) this.appendChild(node);
  }
  attachShadow(init: { mode: string }): FakeElement {
    this.shadow = new FakeElement("#shadow-root");
    this.shadow.attributes.set("mode", init.mode);
    this.shadow.parent = null;
    return this.shadow;
  }
  addEventListener(type: string, listener: Listener): void {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }
  /** Test helper: run the listeners of an event type and return the event. */
  dispatch(type: string, extra: Partial<FakeEvent> = {}): FakeEvent {
    const event: FakeEvent = {
      type,
      defaultPrevented: false,
      preventDefault() {
        this.defaultPrevented = true;
      },
      ...extra,
    };
    for (const listener of this.listeners.get(type) ?? []) listener(event);
    return event;
  }
  classes(): string[] {
    return (this.attributes.get("class") ?? "").split(/\s+/).filter(Boolean);
  }
}

export function findAll(root: FakeElement, className: string): FakeElement[] {
  const found: FakeElement[] = [];
  const visit = (node: FakeElement) => {
    if (node.classes().includes(className)) found.push(node);
    node.children.forEach(visit);
  };
  visit(root);
  return found;
}

export function find(root: FakeElement, className: string): FakeElement {
  const [first] = findAll(root, className);
  if (!first) throw new Error(`no element with class ${className}`);
  return first;
}

export function allElements(root: FakeElement): FakeElement[] {
  return [root, ...root.children.flatMap(allElements)];
}

export type FakeResponse = { status: number; ok: boolean; json(): Promise<unknown> };
export type FetchCall = { url: string; init: Record<string, unknown> };
export type FetchImpl = (url: string, init: Record<string, unknown>) => Promise<FakeResponse>;

export function jsonResponse(body: unknown, status = 200): FakeResponse {
  return { status, ok: status >= 200 && status < 300, json: async () => body };
}

export type LoadOptions = {
  attributes?: Record<string, string>;
  fetch?: FetchImpl;
  readyState?: "loading" | "complete";
};

export type Loaded = {
  document: {
    head: FakeElement;
    body: FakeElement;
    readyState: string;
    currentScript: FakeElement | null;
    listeners: Map<string, Listener[]>;
  };
  dalila: {
    setContext(value: unknown): void;
    getContext(): { zone: number | null; lot: number | null; language: string };
    open(): void;
    close(): void;
    version: string;
  };
  calls: FetchCall[];
  warnings: unknown[][];
  defines: string[];
  timers: Map<number, () => void>;
  host(): FakeElement;
  shadow(): FakeElement;
  /** Evaluate the script again in the same page (a second load). */
  loadAgain(): void;
  /** Deliver pending style mutations to the observers, as the browser does after a task. */
  flushObservers(): void;
  /** Let pending promises settle. */
  settle(): Promise<void>;
  fireTimers(): void;
};

const SOURCE = readFileSync(new URL("../public/widget.js", import.meta.url), "utf8");

export function loadWidget(options: LoadOptions = {}): Loaded {
  const calls: FetchCall[] = [];
  const warnings: unknown[][] = [];
  const defines: string[] = [];
  const timers = new Map<number, () => void>();
  let timerId = 0;
  const registry = new Map<string, new () => FakeElement>();
  FakeMutationObserver.all = [];
  FakeStyle.normalize = (_name, value) => value;

  const documentRoot = new FakeElement("#document");
  documentRoot.isDocumentRoot = true;
  const html = new FakeElement("html");
  const head = new FakeElement("head");
  const body = new FakeElement("body");
  documentRoot.appendChild(html);
  html.appendChild(head);
  html.appendChild(body);

  const script = new FakeElement("script");
  for (const [name, value] of Object.entries(options.attributes ?? {})) script.setAttribute(name, value);

  const documentFake = {
    head,
    body,
    readyState: options.readyState ?? "complete",
    currentScript: script as FakeElement | null,
    listeners: new Map<string, Listener[]>(),
    createElement(tag: string): FakeElement {
      const Custom = registry.get(tag);
      const node = Custom ? new Custom() : new FakeElement(tag);
      node.tagName = tag;
      return node;
    },
    addEventListener(type: string, listener: Listener): void {
      documentFake.listeners.set(type, [...(documentFake.listeners.get(type) ?? []), listener]);
    },
  };

  const customElements = {
    get: (name: string) => registry.get(name),
    define: (name: string, ctor: new () => FakeElement) => {
      defines.push(name);
      registry.set(name, ctor);
    },
  };

  const fetchImpl: FetchImpl = options.fetch ?? (async () => jsonResponse({}));
  const sandbox: Record<string, unknown> = {
    document: documentFake,
    customElements,
    HTMLElement: FakeElement,
    MutationObserver: FakeMutationObserver,
    AbortController,
    console: { warn: (...args: unknown[]) => warnings.push(args) },
    fetch: (url: string, init: Record<string, unknown>) => {
      calls.push({ url, init });
      return fetchImpl(url, init);
    },
    setTimeout: (callback: () => void) => {
      timerId += 1;
      timers.set(timerId, callback);
      return timerId;
    },
    clearTimeout: (id: number) => {
      timers.delete(id);
    },
  };
  sandbox.window = sandbox;
  const context = vm.createContext(sandbox);
  const run = () => {
    documentFake.currentScript = script;
    vm.runInContext(SOURCE, context, { filename: "widget.js" });
  };
  run();

  const host = () => {
    const found = body.children.find((child) => child.tagName === "dalila-widget");
    if (!found) throw new Error("no dalila-widget in body");
    return found;
  };

  return {
    document: documentFake,
    get dalila() {
      return sandbox.Dalila as Loaded["dalila"];
    },
    calls,
    warnings,
    defines,
    timers,
    host,
    shadow: () => {
      const root = host().shadow;
      if (!root) throw new Error("host has no shadow root");
      return root;
    },
    loadAgain: run,
    flushObservers: () => {
      for (const observer of FakeMutationObserver.all) {
        const records = observer.pending;
        observer.pending = [];
        if (records.length > 0) observer.callback(records, observer);
      }
    },
    settle: () => new Promise<void>((resolve) => setImmediate(resolve)),
    fireTimers: () => {
      for (const [id, callback] of [...timers]) {
        timers.delete(id);
        callback();
      }
    },
  };
}
