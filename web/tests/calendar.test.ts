import { describe, expect, it } from "vitest";
import { calendarEvents, monthGrid, parseMonth, shiftMonth, upcomingSessions } from "@/lib/calendar";
import type { Assignment, ScheduleResult } from "@/lib/seances";

function assignment(over: Partial<Assignment>): Assignment {
  return {
    lot_id: "12",
    n: 12,
    j120: null,
    needs_commission: true,
    release_date: null,
    commission_session: null,
    board_session: null,
    projected_signature: null,
    expired: false,
    waiting_days: null,
    flags: [],
    ...over,
  };
}

function schedule(assignments: Assignment[], session_load: ScheduleResult["session_load"] = []): ScheduleResult {
  return {
    solver_status: "OPTIMAL",
    assignments,
    expired_count: 0,
    already_expired: [],
    session_load,
    label: "simulé",
    run: { as_of: "2026-11-28", n_runs: 1, assumptions: [], settings: { commission_capacity: 5, board_capacity: 4, horizon_days: 120 } },
    current_practice: null,
  } as ScheduleResult;
}

describe("month parameter", () => {
  it("accepts YYYY-MM only", () => {
    expect(parseMonth("2026-12")).toBe("2026-12");
    expect(parseMonth(["2027-01", "x"])).toBe("2027-01");
    expect(parseMonth("2026-13")).toBeNull();
    expect(parseMonth("2026-1")).toBeNull();
    expect(parseMonth(undefined)).toBeNull();
  });

  it("shifts across year boundaries", () => {
    expect(shiftMonth("2026-12", 1)).toBe("2027-01");
    expect(shiftMonth("2027-01", -1)).toBe("2026-12");
    expect(shiftMonth("2026-11", 14)).toBe("2028-01");
  });
});

describe("month grid", () => {
  it("starts on Monday and covers whole weeks", () => {
    // 1 December 2026 is a Tuesday: the grid opens on Monday 30 November
    const grid = monthGrid("2026-12", [], "2026-11-28");
    expect(grid[0][0]).toMatchObject({ date: "2026-11-30", inMonth: false });
    expect(grid[0][1]).toMatchObject({ date: "2026-12-01", day: 1, inMonth: true });
    expect(grid).toHaveLength(5);
    expect(grid.at(-1)!.at(-1)!.date).toBe("2027-01-03");
  });

  it("marks today and places events on their day", () => {
    const events = calendarEvents(schedule([assignment({ commission_session: "2026-11-30", j120: "2026-11-30" })]));
    const grid = monthGrid("2026-11", events, "2026-11-28");
    const flat = grid.flat();
    expect(flat.find((d) => d.today)?.date).toBe("2026-11-28");
    expect(flat.find((d) => d.date === "2026-11-30")!.events.map((e) => e.kind)).toEqual(["commission", "j120"]);
  });
});

describe("events", () => {
  it("groups lots by session and keeps the session load", () => {
    const events = calendarEvents(
      schedule(
        [
          assignment({ lot_id: "11-1", n: 11, commission_session: "2026-12-19", board_session: "2027-01-14", j120: "2026-12-09", expired: true }),
          assignment({ lot_id: "12", n: 12, commission_session: "2026-12-19", board_session: "2027-01-14", j120: "2026-12-20" }),
        ],
        [{ kind: "commission", date: "2026-12-19", capacity: 5, used: 2 }],
      ),
    );
    const commission = events.find((e) => e.kind === "commission")!;
    expect(commission).toMatchObject({ date: "2026-12-19", used: 2, capacity: 5 });
    expect(commission.lots.map((l) => l.lot_id)).toEqual(["11-1", "12"]);
    expect(events.filter((e) => e.kind === "j120").map((e) => e.date)).toEqual(["2026-12-09", "2026-12-20"]);
    expect(events.map((e) => e.date)).toEqual([...events.map((e) => e.date)].sort());
  });

  it("lists upcoming sessions only, from a date", () => {
    const events = calendarEvents(
      schedule([assignment({ commission_session: "2026-11-20", board_session: "2026-12-10", j120: "2026-12-01" })]),
    );
    expect(upcomingSessions(events, "2026-11-28").map((e) => e.kind)).toEqual(["board"]);
  });
});
