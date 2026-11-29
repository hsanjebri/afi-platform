"use server";

import { unstable_rethrow } from "next/navigation";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { isZoneLots, type ZoneLotsResult } from "@/lib/dalila-map-types";

/**
 * The lots of one zone, read on demand when the visitor picks the zone. Every failure becomes a state the
 * screen shows; only Next.js control-flow errors pass through.
 */
export async function loadZoneLots(zoneCode: number): Promise<ZoneLotsResult> {
  if (!Number.isSafeInteger(zoneCode) || zoneCode < 1) return { ok: false, reason: "invalid" };
  try {
    const body = await apiGet<unknown>(`/dalila/zones/${zoneCode}/lots`);
    if (!isZoneLots(body) || body.zone_code !== zoneCode) return { ok: false, reason: "invalid" };
    return { ok: true, data: body };
  } catch (error) {
    if (error instanceof ApiUnavailable) {
      return { ok: false, reason: error.status === 404 ? "not_found" : "unavailable" };
    }
    unstable_rethrow(error);
    return { ok: false, reason: "unavailable" };
  }
}
