import { beforeEach, describe, expect, it, vi } from "vitest";

const apiGetBinary = vi.fn();
vi.mock("@/lib/api", () => ({ apiGetBinary: (path: string) => apiGetBinary(path) }));

import { GET } from "@/app/api/dalila/study/route";

const call = (query: string) => GET(new Request(`http://web.example/api/dalila/study?${query}`));

beforeEach(() => {
  apiGetBinary.mockReset();
  apiGetBinary.mockResolvedValue({
    ok: true,
    body: new TextEncoder().encode("%PDF-1.7").buffer,
    contentType: "application/pdf",
    disposition: 'attachment; filename="study-12.pdf"',
  });
});

describe("GET /api/dalila/study", () => {
  it.each(["0", "-1", "1.5", "abc", ""])("lot_id %j gives 422 without calling the API", async (lot) => {
    const res = await call(`lot_id=${lot}&lang=fr`);
    expect(res.status).toBe(422);
    expect(apiGetBinary).not.toHaveBeenCalled();
  });

  it("a missing lot_id gives 422", async () => {
    expect((await call("lang=fr")).status).toBe(422);
    expect(apiGetBinary).not.toHaveBeenCalled();
  });

  it.each(["de", "", "FR"])("lang %j gives 422 without calling the API", async (lang) => {
    expect((await call(`lot_id=12&lang=${lang}`)).status).toBe(422);
    expect(apiGetBinary).not.toHaveBeenCalled();
  });

  it("a missing lang gives 422", async () => {
    expect((await call("lot_id=12")).status).toBe(422);
  });

  it("forwards the exact path and returns the PDF as an attachment", async () => {
    const res = await call("lot_id=12&lang=ar");
    expect(apiGetBinary).toHaveBeenCalledWith("/dalila/study?lot_id=12&lang=ar");
    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toBe("application/pdf");
    expect(res.headers.get("content-disposition")).toBe('attachment; filename="study-12.pdf"');
    expect(await res.text()).toBe("%PDF-1.7");
  });

  it("replaces an unsafe disposition by a plain attachment", async () => {
    apiGetBinary.mockResolvedValue({
      ok: true,
      body: new ArrayBuffer(1),
      contentType: "application/pdf",
      disposition: 'inline; filename="../x"',
    });
    const res = await call("lot_id=12&lang=en");
    expect(res.headers.get("content-disposition")).toMatch(/^attachment; filename="[A-Za-z0-9._-]+"$/);
  });

  it("keeps an upstream 404 as 404", async () => {
    apiGetBinary.mockResolvedValue({ ok: false, status: 404 });
    expect((await call("lot_id=12&lang=fr")).status).toBe(404);
  });

  it.each([500, 0, 422])("maps upstream %i to 503", async (status) => {
    apiGetBinary.mockResolvedValue({ ok: false, status });
    expect((await call("lot_id=12&lang=fr")).status).toBe(503);
  });
});
