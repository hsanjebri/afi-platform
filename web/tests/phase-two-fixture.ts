/** An invented phase 2 payload shaped like the API's JSON (Decimals as strings). No real data. */
import { parsePhaseTwo, type PhaseTwoCharts } from "@/lib/rassed-phase-two";

type Json = Record<string, unknown>;

const counts = (lots: number, signed: number, open: number, expired: number, unsuccessful = 0, validated = 0, proposed = 0): Json => ({
  lots,
  signed,
  open,
  expired,
  unsuccessful,
  validated,
  proposed,
});

export function apiPayload(over: Json = {}): Json {
  return {
    as_of: "2026-11-27",
    committee_load_status: "computed",
    committee_load: {
      optimised: [
        { kind: "commission", date: "2026-12-01", used: 5, capacity: 5, full: true },
        { kind: "board", date: "2026-12-08", used: 1, capacity: 3, full: false },
        { kind: "commission", date: "2026-12-15", used: 2, capacity: 5, full: false },
      ],
      current_practice: [
        { kind: "commission", date: "2026-12-01", used: 5, capacity: 5, full: true },
        { kind: "board", date: "2026-12-08", used: 3, capacity: 3, full: true },
        { kind: "commission", date: "2026-12-15", used: 5, capacity: 5, full: true },
        { kind: "commission", date: "2026-12-22", used: 1, capacity: 5, full: false },
      ],
      full_sessions: 1,
      basis: "simulated",
      label: "simulé",
      filters_apply: false,
      assumption: "calendrier supposé : une séance de commission tous les 14 jours (capacité 5 dossiers)",
      heading: { key: "committeeLoad.full", params: { full: 1, sessions: 3 } },
    },
    penalties: {
      as_of: "2026-11-27",
      bars: [
        { ref: "S-03", state: "late_delivered", days_late: 66, penalty_pct: "5.00", uncapped_pct: "16.50", cap_pct: "5.00", capped: true, flags: ["sample_data"] },
        { ref: "S-04", state: "late_ongoing", days_late: 27, penalty_pct: "2.70", uncapped_pct: "2.70", cap_pct: "5.00", capped: false, flags: [] },
        { ref: "S-05", state: "in_progress", days_late: 0, penalty_pct: "0.00", uncapped_pct: "0.00", cap_pct: "5.00", capped: false, flags: [] },
      ],
      contracts: 4,
      late_contracts: 2,
      capped_contracts: 1,
      not_computable: 1,
      basis: "sample",
      label: "simulé",
      filters_apply: false,
      heading: { key: "penalties.capped", params: { capped: 1, contracts: 3 } },
    },
    budget: {
      as_of: "2026-11-27",
      points: [
        { month: "2026-09", committed_cum: "3000000.000", paid_cum: "1500000.000" },
        { month: "2026-10", committed_cum: "4000000.000", paid_cum: "2000000.000" },
        { month: "2026-11", committed_cum: "5085000.000", paid_cum: "3332000.000" },
      ],
      committed_total: "5085000.000",
      paid_total: "3332000.000",
      undated: 1,
      basis: "sample",
      label: "simulé",
      filters_apply: false,
      heading: { key: "budget.progress", params: { paid_pct: 65 } },
    },
    zones: {
      as_of: "2026-11-27",
      governorates: [
        { governorate: "بنزرت", ...counts(5, 2, 2, 1, 0, 3, 2), zones: [{ zone: "Z1", ...counts(5, 2, 2, 1, 0, 3, 2) }] },
        { governorate: "تونس", ...counts(2, 0, 2, 0, 0, 0, 2), zones: [{ zone: "unset", ...counts(2, 0, 2, 0, 0, 0, 2) }] },
        { governorate: null, ...counts(1, 0, 1, 0), zones: [{ zone: "Z9", ...counts(1, 0, 1, 0) }] },
      ],
      unlocated: 4,
      validated: 3,
      proposed: 4,
      applied: { start: null, end: null, zone: null, procedure: null, directorate: null, lots_total: 12, lots_selected: 12, undated_excluded: 0 },
      basis: "tracking",
      heading: { key: "zones.progress", params: { zones: 3, signed: 2, lots: 12 } },
    },
    ...over,
  };
}

export function charts(over: Json = {}): PhaseTwoCharts {
  const parsed = parsePhaseTwo(apiPayload(over));
  if (!parsed) throw new Error("fixture does not parse");
  return parsed;
}
