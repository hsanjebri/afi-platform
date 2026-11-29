import { describe, expect, it } from "vitest";

import { DalilaClient, DalilaError, RateLimited, type ConverseRequest, type StreamEvent } from "../src/client.js";

const DEVICE = "device-0123456789ab";
const ORIGIN = "https://integrator.example";
const KEY = "dik_" + "a".repeat(12) + "_" + "s".repeat(43);

interface RecordedFetch {
  calls: [string, RequestInit][];
  fetch: typeof fetch;
}

function recordedFetch(response: Response): RecordedFetch {
  const calls: [string, RequestInit][] = [];
  const impl = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    calls.push([String(input), init ?? {}]);
    return response;
  };
  return { calls, fetch: impl as typeof fetch }; // structurally identical to fetch; only the signature is narrowed
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

function sseResponse(frames: string[], error?: Error): Response {
  const encoder = new TextEncoder();
  let index = 0;
  const stream = new ReadableStream<Uint8Array>({
    pull(controller) {
      if (index < frames.length) {
        controller.enqueue(encoder.encode(frames[index]));
        index += 1;
      } else if (error) {
        controller.error(error);
      } else {
        controller.close();
      }
    },
  });
  return new Response(stream, { status: 200, headers: { "content-type": "text/event-stream" } });
}

const REPLY = {
  conversation_id: "a".repeat(32),
  step: "governorate",
  text: "Choisissez un gouvernorat.",
  tags: [],
  choices: [],
  ranked: [],
  candidates: null,
  outcome: "question",
  model_written: false,
  grounding_problems: [],
  simulated: false,
};

const REQUEST: ConverseRequest = { device_id: DEVICE, text: "bonjour" };

function make(transport: RecordedFetch): DalilaClient {
  return new DalilaClient({ apiKey: KEY, baseUrl: "https://testserver", origin: ORIGIN, fetchImpl: transport.fetch });
}

describe("DalilaClient", () => {
  it("calls converse with the bearer key and the origin", async () => {
    const transport = recordedFetch(jsonResponse(REPLY));
    const reply = await make(transport).converse(REQUEST);
    expect(reply.step).toBe("governorate");
    const [url, init] = transport.calls[0];
    expect(url).toBe("https://testserver/v1/dalila/conversation");
    const headers = new Headers(init.headers);
    expect(headers.get("Authorization")).toMatch(/^Bearer dik_/);
    expect(headers.get("Origin")).toBe(ORIGIN);
  });

  it("raises a typed error on 401", async () => {
    await expect(make(recordedFetch(jsonResponse({ error: "bad_key" }, 401))).converse(REQUEST))
      .rejects.toMatchObject({ status: 401, code: "bad_key" });
  });

  it("raises RateLimited with the code-computed retry_after on 429", async () => {
    const transport = recordedFetch(jsonResponse({ error: "rate_limited", retry_after: 42 }, 429));
    const failure = await make(transport).converse(REQUEST).catch((error: unknown) => error);
    expect(failure).toBeInstanceOf(RateLimited);
    if (!(failure instanceof RateLimited)) throw new Error("expected RateLimited");
    expect(failure.status).toBe(429);
    expect(failure.retryAfter).toBe(42);
  });

  it("streams meta, delta, reply and done in order", async () => {
    const reply = { ...REPLY, text: "Deux morceaux." };
    const frames = [
      'event: meta\ndata: {"step": "governorate"}\n\n',
      'event: delta\ndata: {"text": "Deux "}\n\n',
      'event: delta\ndata: {"text": "morceaux."}\n\n',
      `event: reply\ndata: ${JSON.stringify(reply)}\n\n`,
      'event: done\ndata: {"conversation_id": "a"}\n\n',
    ];
    const events: StreamEvent[] = [];
    for await (const event of make(recordedFetch(sseResponse(frames))).stream(REQUEST)) events.push(event);
    expect(events.map((event) => event.event)).toEqual(["meta", "delta", "delta", "reply", "done"]);
    const deltas = events.filter((event) => event.event === "delta").map((event) => event.data["text"]).join("");
    expect(deltas).toBe(events[3].data["text"]);
  });

  it("a cut stream rejects and never emits done", async () => {
    const transport = recordedFetch(sseResponse(['event: meta\ndata: {"step": "governorate"}\n\n'],
      new Error("connection cut")));
    const seen: string[] = [];
    await expect(async () => {
      for await (const event of make(transport).stream(REQUEST)) seen.push(event.event);
    }).rejects.toThrow("connection cut");
    expect(seen).toEqual(["meta"]);
  });

  it("does not accept a missing key", () => {
    expect(() => new DalilaClient({ fetchImpl: recordedFetch(jsonResponse(REPLY)).fetch }))
      .toThrow(/integrator key/);
  });

  it("keeps the key out of an error message", async () => {
    const transport = recordedFetch(jsonResponse({ error: "scope" }, 403));
    const failure = await make(transport).converse(REQUEST).catch((error: unknown) => error);
    expect(failure).toBeInstanceOf(DalilaError);
    if (!(failure instanceof DalilaError)) throw new Error("expected DalilaError");
    expect(failure.message).not.toContain(KEY);
  });
});
