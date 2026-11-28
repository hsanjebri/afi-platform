import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (name: string) => (name === "afi_web_session" ? { value: "tok123" } : undefined) }),
}));

import { SESSION_COOKIE } from "@/lib/auth/cookie";
import { parseDraftId, safeDisposition } from "@/lib/draft-download";
import { GET } from "@/app/api/drafts/[id]/document/route";

const call = (id: string) => GET(new Request("http://web/x"), { params: Promise.resolve({ id }) });

describe("parseDraftId", () => {
  it.each([
    ["1", 1],
    ["42", 42],
    ["2147483647", 2147483647],
    ["0", null],
    ["-1", null],
    ["1e3", null],
    ["12a", null],
    ["2147483648", null],
    ["", null],
  ])("%j -> %j", (raw, expected) => {
    expect(parseDraftId(raw)).toBe(expected);
  });
});

describe("safeDisposition", () => {
  const fallback = 'attachment; filename="document.docx"';
  it("keeps a plain filename", () => {
    expect(safeDisposition('attachment; filename="lettre_12-a.docx"')).toBe('attachment; filename="lettre_12-a.docx"');
  });
  it.each([
    ['attachment; filename="a"b.docx"'],
    ['attachment; filename="../a.docx"'],
    ['attachment; filename="a\r\nSet-Cookie: x=1.docx"'],
    ['attachment; filename="a.docx"\r\nX: y'],
    ['inline; filename="a.docx"'],
    [null],
  ])("replaces %j by the default", (value) => {
    expect(safeDisposition(value)).toBe(fallback);
  });
});

describe("document route", () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    expect(SESSION_COOKIE).toBe("afi_web_session");
    delete process.env.API_SESSION_COOKIE;
    process.env.API_URL = "http://api.test";
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("proxy forwards the session cookie", async () => {
    fetchMock.mockResolvedValue(new Response(new Uint8Array([1]), { status: 200 }));
    await call("7");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://api.test/drafts/7/document");
    expect(init.headers.cookie).toBe("afi_session=tok123");
  });

  it("proxy forwards the cookie under API_SESSION_COOKIE when set", async () => {
    process.env.API_SESSION_COOKIE = "other";
    fetchMock.mockResolvedValue(new Response(new Uint8Array([1]), { status: 200 }));
    await call("7");
    expect(fetchMock.mock.calls[0][1].headers.cookie).toBe("other=tok123");
  });

  it.each([403, 404])("proxy passes the status through (%i)", async (status) => {
    fetchMock.mockResolvedValue(new Response("detail", { status }));
    const res = await call("7");
    expect(res.status).toBe(status);
    expect((await res.arrayBuffer()).byteLength).toBe(0);
  });

  it("proxy answers 502 when the fetch fails", async () => {
    fetchMock.mockRejectedValue(new Error("down"));
    const res = await call("7");
    expect(res.status).toBe(502);
    expect((await res.arrayBuffer()).byteLength).toBe(0);
  });

  it("proxy returns the bytes unchanged", async () => {
    const bytes = new Uint8Array(256).map((_, i) => i);
    const type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
    fetchMock.mockResolvedValue(
      new Response(bytes, {
        status: 200,
        headers: { "content-type": type, "content-disposition": 'attachment; filename="a"b.docx"' },
      }),
    );
    const res = await call("7");
    expect(res.status).toBe(200);
    expect(new Uint8Array(await res.arrayBuffer())).toEqual(bytes);
    expect(res.headers.get("content-type")).toBe(type);
    expect(res.headers.get("content-disposition")).toBe('attachment; filename="document.docx"');
  });

  it("keeps a safe disposition from the API", async () => {
    fetchMock.mockResolvedValue(
      new Response(new Uint8Array([1]), { status: 200, headers: { "content-disposition": 'attachment; filename="l-1.docx"' } }),
    );
    expect((await call("7")).headers.get("content-disposition")).toBe('attachment; filename="l-1.docx"');
  });

  it.each(["0", "-1", "1e3", "12a", "2147483648", ""])("invalid id %j never calls upstream", async (id) => {
    const res = await call(id);
    expect(res.status).toBe(404);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
