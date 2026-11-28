"use server";

import { apiPost } from "@/lib/api";
import { clampScenario, isNeutral, movedRisks, savedLots, whatIfRequest, type WhatIfResult } from "@/lib/seances";

export interface WhatIfSummary {
  saved: string[];
  expectedOld: number;
  expectedNew: number;
  expiredOld: number;
  expiredNew: number;
  moved: Array<{ lot_id: string; n: number; old_risk: number; new_risk: number; old_simulated: boolean; new_simulated: boolean }>;
}

export type WhatIfOutcome = { ok: true; summary: WhatIfSummary } | { ok: false; status: number };

/**
 * Runs one scenario through POST /or/what-if. A simulation only: nothing is scheduled, booked or sent (BF18).
 * The scenario's reference day, horizon and capacity come from the schedule the page was built from.
 */
export async function runWhatIf(raw: {
  extraPerWeek: number;
  extraKind: string;
  fasterPct: number;
  asOf: string;
  horizonDays: number;
  commissionCapacity: number;
  boardCapacity: number;
}): Promise<WhatIfOutcome> {
  const scenario = clampScenario(raw);
  if (isNeutral(scenario)) return { ok: false, status: 422 };
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(raw.asOf))) return { ok: false, status: 422 };
  const horizon = Math.min(730, Math.max(7, Math.trunc(Number(raw.horizonDays)) || 180));
  const cap = (v: unknown, fallback: number) => Math.min(50, Math.max(1, Math.trunc(Number(v)) || fallback));
  const capacity = { commission: cap(raw.commissionCapacity, 5), board: cap(raw.boardCapacity, 10) };
  const result = await apiPost<WhatIfResult>("/or/what-if", whatIfRequest(scenario, raw.asOf, horizon, capacity));
  if (!result.ok) return { ok: false, status: result.status };
  const r = result.data;
  return {
    ok: true,
    summary: {
      saved: savedLots(r),
      expectedOld: r.expected_expirations_old,
      expectedNew: r.expected_expirations_new,
      expiredOld: r.old_schedule.expired_count,
      expiredNew: r.new_schedule.expired_count,
      moved: movedRisks(r)
        .slice(0, 8)
        .map((d) => ({
          lot_id: d.lot_id,
          n: d.n,
          old_risk: d.old_risk!,
          new_risk: d.new_risk!,
          old_simulated: d.old_simulated,
          new_simulated: d.new_simulated,
        })),
    },
  };
}
