import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => undefined }) }));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  apiGet: vi.fn(),
}));

import { ApiUnavailable, apiGet } from "@/lib/api";
import { loadZoneLots } from "@/app/[locale]/(dalila)/dalila/map-actions";

const get = vi.mocked(apiGet);

const zoneLots = (zone_code: number) => ({
  zone_code,
  lots: [
    {
      lot_id: 7,
      lot_number: "L-7",
      state_code: 1,
      code_meanings: "",
      footprint_status: "missing",
      footprints: [],
      sources: [],
    },
  ],
  unmatched_footprints: [],
  data_version: "v-test",
});

beforeEach(() => get.mockReset());

describe("loadZoneLots", () => {
  it("test_valid_code_returns_lots", async () => {
    const body = zoneLots(12);
    get.mockResolvedValue(body);
    expect(await loadZoneLots(12)).toEqual({ ok: true, data: body });
  });

  it("test_invalid_codes_never_call_api", async () => {
    for (const code of [0, -1, 1.5, NaN, Infinity, Number.MAX_SAFE_INTEGER + 1]) {
      expect(await loadZoneLots(code)).toEqual({ ok: false, reason: "invalid" });
    }
    expect(get).not.toHaveBeenCalled();
  });

  it("test_not_found_maps_404", async () => {
    get.mockRejectedValueOnce(new ApiUnavailable("gone", 404));
    expect(await loadZoneLots(3)).toEqual({ ok: false, reason: "not_found" });
  });

  it("test_unavailable_maps_401_403_503_and_network", async () => {
    for (const status of [401, 403, 503, 0]) {
      get.mockRejectedValueOnce(new ApiUnavailable("down", status));
      expect(await loadZoneLots(3)).toEqual({ ok: false, reason: "unavailable" });
    }
  });

  it("test_malformed_body_is_invalid", async () => {
    for (const body of [null, "x", { zone_code: 3 }, { ...zoneLots(3), lots: "no" }]) {
      get.mockResolvedValueOnce(body);
      expect(await loadZoneLots(3)).toEqual({ ok: false, reason: "invalid" });
    }
  });

  it("test_mismatched_zone_code_is_invalid", async () => {
    get.mockResolvedValue(zoneLots(4));
    expect(await loadZoneLots(3)).toEqual({ ok: false, reason: "invalid" });
  });

  it("test_path_uses_code", async () => {
    get.mockResolvedValue(zoneLots(25));
    await loadZoneLots(25);
    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith("/dalila/zones/25/lots");
  });

  it("test_truncated_json_is_unavailable", async () => {
    get.mockRejectedValueOnce(new SyntaxError("Unexpected end of JSON input"));
    expect(await loadZoneLots(3)).toEqual({ ok: false, reason: "unavailable" });
  });

  it("test_body_read_error_is_unavailable", async () => {
    get.mockRejectedValueOnce(new TypeError("terminated"));
    expect(await loadZoneLots(3)).toEqual({ ok: false, reason: "unavailable" });
  });

  it("test_next_control_flow_errors_propagate", async () => {
    const notFound = Object.assign(new Error("NEXT_HTTP_ERROR_FALLBACK;404"), {
      digest: "NEXT_HTTP_ERROR_FALLBACK;404",
    });
    get.mockRejectedValueOnce(notFound);
    await expect(loadZoneLots(3)).rejects.toBe(notFound);
  });
});
