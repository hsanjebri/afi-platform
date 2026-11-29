/**
 * Thin client for the Dalila public API. Models come from the frozen OpenAPI spec (src/models.ts).
 * The key is the argument or DALILA_API_KEY; it never appears in an error message.
 */
import type { components } from "./models.js";

export type ConverseRequest = components["schemas"]["ConverseRequest"];
export type ConverseReply = components["schemas"]["ConverseReply"];
export type ResumeRequest = components["schemas"]["ResumeRequest"];
export type ErrorBody = components["schemas"]["ErrorBody"];

export type StreamEventName = "meta" | "delta" | "reply" | "done" | "error";

export interface StreamEvent {
  event: StreamEventName;
  data: Record<string, unknown>;
}

export class DalilaError extends Error {
  readonly status: number;
  readonly code: string;
  readonly retryAfter: number | null;

  constructor(status: number, code: string, retryAfter: number | null = null) {
    super(`${status} ${code}`);
    this.name = "DalilaError";
    this.status = status;
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

export class RateLimited extends DalilaError {
  constructor(code: string, retryAfter: number | null) {
    super(429, code, retryAfter);
    this.name = "RateLimited";
  }
}

export interface DalilaClientOptions {
  apiKey?: string;
  baseUrl?: string;
  origin?: string;
  fetchImpl?: typeof fetch;
}

function envKey(): string {
  const proc = (globalThis as { process?: { env?: Record<string, string | undefined> } }).process;
  return proc?.env?.DALILA_API_KEY ?? "";
}

async function refusal(response: Response): Promise<DalilaError> {
  let code = "http_error";
  let retryAfter: number | null = null;
  try {
    const body = (await response.json()) as Partial<ErrorBody>;
    if (typeof body.error === "string") code = body.error;
    if (typeof body.retry_after === "number") retryAfter = body.retry_after;
  } catch {
    // a non-JSON refusal keeps the generic code; the body is never echoed
  }
  if (response.status === 429) return new RateLimited(code, retryAfter);
  return new DalilaError(response.status, code, retryAfter);
}

export class DalilaClient {
  private readonly key: string;
  private readonly baseUrl: string;
  private readonly origin?: string;
  private readonly fetchImpl: typeof fetch;

  constructor(options: DalilaClientOptions = {}) {
    const key = options.apiKey ?? envKey();
    if (!key) throw new Error("an integrator key is required (apiKey or DALILA_API_KEY)");
    this.key = key;
    this.baseUrl = (options.baseUrl ?? "https://dalila.afi.tn").replace(/\/$/, "");
    this.origin = options.origin;
    this.fetchImpl = options.fetchImpl ?? fetch;
  }

  private headers(extra: Record<string, string> = {}): Record<string, string> {
    const headers: Record<string, string> = { Authorization: `Bearer ${this.key}`, ...extra };
    if (this.origin) headers.Origin = this.origin;
    return headers;
  }

  private async checked(response: Response): Promise<Response> {
    if (!response.ok) throw await refusal(response);
    return response;
  }

  async converse(body: ConverseRequest): Promise<ConverseReply> {
    const response = await this.checked(await this.fetchImpl(`${this.baseUrl}/v1/dalila/conversation`, {
      method: "POST",
      headers: this.headers({ "content-type": "application/json" }),
      body: JSON.stringify(body),
    }));
    return (await response.json()) as ConverseReply;
  }

  async resume(body: ResumeRequest): Promise<ConverseReply> {
    const response = await this.checked(await this.fetchImpl(`${this.baseUrl}/v1/dalila/conversation/resume`, {
      method: "POST",
      headers: this.headers({ "content-type": "application/json" }),
      body: JSON.stringify(body),
    }));
    return (await response.json()) as ConverseReply;
  }

  async forget(deviceId: string, conversationId: string): Promise<void> {
    const response = await this.checked(await this.fetchImpl(
      `${this.baseUrl}/v1/dalila/conversation/${conversationId}`,
      { method: "DELETE", headers: this.headers({ "X-Device-Id": deviceId }) },
    ));
    if (response.status !== 204) throw new DalilaError(response.status, "unexpected_status");
  }

  async *stream(body: ConverseRequest): AsyncGenerator<StreamEvent> {
    const response = await this.checked(await this.fetchImpl(`${this.baseUrl}/v1/dalila/conversation/stream`, {
      method: "POST",
      headers: this.headers({ "content-type": "application/json", accept: "text/event-stream" }),
      body: JSON.stringify(body),
    }));
    if (!response.body) throw new DalilaError(response.status, "no_stream");
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    try {
      for (;;) {
        const { done, value } = await reader.read(); // a cut connection rejects here: no done is fabricated
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let boundary = buffer.indexOf("\n\n");
        while (boundary >= 0) {
          const frame = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          const event = parseFrame(frame);
          if (event) yield event;
          boundary = buffer.indexOf("\n\n");
        }
      }
      const last = parseFrame(buffer);
      if (last) yield last;
    } finally {
      reader.releaseLock();
    }
  }
}

function isEventName(value: string): value is StreamEventName {
  return value === "meta" || value === "delta" || value === "reply" || value === "done" || value === "error";
}

function parseFrame(frame: string): StreamEvent | null {
  let name: StreamEventName | null = null;
  const data: string[] = [];
  for (const raw of frame.replace(/\r\n/g, "\n").split("\n")) {
    if (raw.startsWith("event:")) {
      const candidate = raw.slice("event:".length).trim();
      if (isEventName(candidate)) name = candidate;
    } else if (raw.startsWith("data:")) data.push(raw.slice("data:".length).trim());
  }
  if (!name) return null;
  return { event: name, data: data.length ? (JSON.parse(data.join("")) as Record<string, unknown>) : {} };
}
