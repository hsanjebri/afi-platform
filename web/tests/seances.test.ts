import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import {
  addDays,
  axisFor,
  clampScenario,
  dayNumber,
  extraSessions,
  isNeutral,
  monthTicks,
  movedRisks,
  percent,
  planRows,
  position,
  savedLots,
  summarizePlans,
  whatIfRequest,
  type Assignment,
  type ScheduleResult,
  type WhatIfResult,
} from "@/lib/seances";

const AS_OF = "2026-11-27";

const assignment = (lot_id: string, over: Partial<Assignment> = {}): Assignment => ({
  lot_id,
  n: Number(lot_id.split(".")[0]),
  j120: "2027-01-10",
  needs_commission: true,
  release_date: AS_OF,
  commission_session: "2026-12-04",
  board_session: "2026-12-23",
  projected_signature: "2027-01-01",
  expired: false,
  waiting_days: 0,
  flags: [],
  ...over,
});

function schedule(optimised: Assignment[], current: Assignment[], saved: string[] = [], lost: string[] = []): ScheduleResult {
  return {
    solver_status: "OPTIMAL",
    assignments: optimised,
    expired_count: optimised.filter((a) => a.expired).length,
    already_expired: ["108"],
    session_load: [],
    label: "simulé",
    run: {
      as_of: AS_OF,
      n_runs: 10000,
      assumptions: [],
      settings: { commission_capacity: 5, board_capacity: 10, horizon_days: 180 },
    },
    current_practice: {
      rule: "Premier arrivé, premier servi",
      assignments: current,
      expired_count: current.filter((a) => a.expired).length,
      session_load: [],
      saved_by_optimisation: saved,
      lost_by_optimisation: lost,
      label: "simulé",
    },
  };
}

describe("dates", () => {
  it("counts whole days in UTC, across months and years", () => {
    expect(dayNumber("2026-12-01") - dayNumber("2026-11-27")).toBe(4);
    expect(addDays("2026-12-30", 3)).toBe("2027-01-02");
    expect(addDays("2027-02-28", 1)).toBe("2027-03-01");
  });
});

describe("planRows", () => {
  it("lines up both plans by lot, saved first, then lost, then by J120", () => {
    const opt = [
      assignment("12", { j120: "2027-02-01" }),
      assignment("11.2", { j120: "2027-01-05" }),
      assignment("10", { board_session: "2026-12-23" }),
      assignment("9", { expired: true }),
    ];
    const now = [
      assignment("12", { j120: "2027-02-01" }),
      assignment("11.2", { j120: "2027-01-05" }),
      assignment("10", { board_session: "2027-01-20", expired: true }),
      assignment("9"),
    ];
    const rows = planRows(schedule(opt, now, ["10"], ["9"]));
    expect(rows.map((r) => r.lot_id)).toEqual(["10", "9", "11.2", "12"]);
    expect(rows[0]).toMatchObject({ outcome: "saved", moved: true });
    expect(rows[1].outcome).toBe("lost");
    expect(rows[2]).toMatchObject({ outcome: "same", moved: false });
    expect(rows[0].current?.board_session).toBe("2027-01-20");
  });

  it("works without a current practice (an older API)", () => {
    const s = { ...schedule([assignment("5")], []), current_practice: null };
    const rows = planRows(s);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ current: null, outcome: "same", moved: false });
    expect(summarizePlans(s, rows).expiredNow).toBe(s.expired_count);
  });

  it("summarises lots, expirations, saved, lost and moved", () => {
    const opt = [assignment("1"), assignment("2", { expired: true }), assignment("3", { commission_session: "2026-12-18" })];
    const now = [assignment("1", { expired: true }), assignment("2", { expired: true }), assignment("3")];
    const s = schedule(opt, now, ["1"]);
    expect(summarizePlans(s, planRows(s))).toEqual({ lots: 3, expiredNow: 2, expiredOptimised: 1, saved: 1, lost: 0, moved: 1 });
  });
});

describe("time axis", () => {
  it("starts on the reference day and ends a week after the last date, at least eight weeks wide", () => {
    const rows = planRows(schedule([assignment("1", { j120: "2027-03-01" })], []));
    const axis = axisFor(AS_OF, rows);
    expect(axis.start).toBe(dayNumber(AS_OF));
    expect(axis.end).toBe(dayNumber("2027-03-08"));
    const short = axisFor(AS_OF, planRows(schedule([assignment("1", { j120: "2026-12-01", board_session: null, commission_session: null, projected_signature: null })], [])));
    expect(short.end - short.start).toBe(56);
  });

  it("places dates between 0 and 1, clamped", () => {
    const axis = { start: dayNumber(AS_OF), end: dayNumber(AS_OF) + 100 };
    expect(position(AS_OF, axis)).toBe(0);
    expect(position(addDays(AS_OF, 50), axis)).toBe(0.5);
    expect(position(addDays(AS_OF, -5), axis)).toBe(0);
    expect(position(addDays(AS_OF, 500), axis)).toBe(1);
  });

  it("ticks each first of the month, but not one crowding the start", () => {
    const axis = { start: dayNumber(AS_OF), end: dayNumber("2027-02-15") };
    expect(monthTicks(axis)).toEqual(["2027-01-01", "2027-02-01"]); // 1 December is 4 days in: dropped
    expect(monthTicks(axis, 0)).toEqual(["2026-12-01", "2027-01-01", "2027-02-01"]);
  });
});

describe("what-if request", () => {
  it("clamps the sliders and keeps the kind to commission or board", () => {
    expect(clampScenario({ extraPerWeek: 7, fasterPct: 73, extraKind: "board" })).toEqual({ extraPerWeek: 2, extraKind: "board", fasterPct: 50 });
    expect(clampScenario({ extraPerWeek: -1, fasterPct: "abc", extraKind: "anything" })).toEqual({ extraPerWeek: 0, extraKind: "commission", fasterPct: 0 });
    expect(clampScenario({ extraPerWeek: "1", fasterPct: 24 })).toEqual({ extraPerWeek: 1, extraKind: "commission", fasterPct: 20 });
    expect(isNeutral({ extraPerWeek: 0, extraKind: "board", fasterPct: 0 })).toBe(true);
  });

  it("adds one mid-week session per week over the horizon", () => {
    const one = extraSessions(AS_OF, 1, 20, 5);
    expect(one).toEqual([
      { date: "2026-11-30", capacity: 5 },
      { date: "2026-12-07", capacity: 5 },
      { date: "2026-12-14", capacity: 5 },
    ]);
    const two = extraSessions(AS_OF, 2, 6, 10);
    expect(two.map((s) => s.date)).toEqual(["2026-11-29", "2026-12-01"]);
    expect(extraSessions(AS_OF, 0, 180, 5)).toEqual([]);
  });

  it("builds the POST /or/what-if changes from the scenario", () => {
    const cap = { commission: 5, board: 10 };
    const board = whatIfRequest({ extraPerWeek: 1, extraKind: "board", fasterPct: 30 }, AS_OF, 14, cap);
    expect(board.changes).toEqual({
      extra_board_sessions: [
        { date: "2026-11-30", capacity: 10 },
        { date: "2026-12-07", capacity: 10 },
      ],
      evaluation_factor: 0.7,
    });
    const commission = whatIfRequest({ extraPerWeek: 1, extraKind: "commission", fasterPct: 0 }, AS_OF, 3, cap);
    expect(commission.changes).toEqual({ extra_commission_sessions: [{ date: "2026-11-30", capacity: 5 }] });
    expect(whatIfRequest({ extraPerWeek: 0, extraKind: "board", fasterPct: 0 }, AS_OF, 180, cap).changes).toEqual({});
  });
});

describe("what-if result", () => {
  const result: WhatIfResult = {
    as_of: AS_OF,
    risk_threshold: 0.5,
    lots: [
      { lot_id: "118", n: 118, old_risk: 1, new_risk: 0.2, saved: true, old_simulated: true, new_simulated: true },
      { lot_id: "105", n: 105, old_risk: 0.85, new_risk: 0.6, saved: false, old_simulated: true, new_simulated: true },
      { lot_id: "104.1", n: 104, old_risk: 0.004, new_risk: 0.002, saved: false, old_simulated: true, new_simulated: true },
      { lot_id: "108", n: 108, old_risk: 1, new_risk: 1, saved: false, old_simulated: false, new_simulated: false },
    ],
    expected_expirations_old: 3.6,
    expected_expirations_new: 2.7,
    saved_by_risk: ["118"],
    saved_by_schedule: ["118", "11.2"],
    old_schedule: { expired_count: 3 },
    new_schedule: { expired_count: 2 },
  };

  it("lists each saved lot once, in number order", () => {
    expect(savedLots(result)).toEqual(["11.2", "118"]);
  });

  it("keeps lots whose risk moves by a point or more, biggest drop first", () => {
    expect(movedRisks(result).map((d) => d.lot_id)).toEqual(["118", "105"]);
  });

  it("writes risks as proc_or does", () => {
    expect(percent(0.995, true)).toBe("> 99 %");
    expect(percent(0.004, true)).toBe("< 1 %");
    expect(percent(1, false)).toBe("100 %");
    expect(percent(0.245, true)).toBe("25 %");
    expect(percent(null, true)).toBe("—");
  });
});

describe("planner messages", () => {
  it("labels the plans as simulated in both languages", () => {
    expect(fr.seances.simulated).toMatch(/^Simulé/);
    expect(fr.seances.whatIf.simulated).toMatch(/^Simulé/);
    expect(ar.seances.simulated).toMatch(/^محاكاة/);
    expect(ar.seances.whatIf.simulated).toMatch(/^محاكاة/);
  });

  it("has the Sessions tab next to Alerts", () => {
    expect(fr.rassedNav.sessions).toBe("Séances");
    expect(ar.rassedNav.sessions).toBeTruthy();
  });
});
