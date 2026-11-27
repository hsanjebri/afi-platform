import { describe, expect, it } from "vitest";
import {
  deadlineGauge,
  lotNumber,
  pipeline,
  statusCounts,
  summarize,
  watchlist,
  type Alert,
  type TenderLot,
} from "@/lib/dashboard";

const lot = (id: string, status: TenderLot["status"]): TenderLot => ({ id, n: Number(id), status });
const alert = (lot_id: string, level: Alert["level"], days_left: number, milestone = "j120"): Alert => ({
  lot_id,
  n: Number(lot_id),
  lot_label: `AO ${lot_id}`,
  milestone,
  due: "2026-12-01",
  days_left,
  level,
  kind: "contractual",
  rule_status: "active",
});

describe("statusCounts", () => {
  it("counts every status, zero when absent", () => {
    const c = statusCounts([lot("1", "opened"), lot("2", "opened"), lot("3", "signed")]);
    expect(c.opened).toBe(2);
    expect(c.signed).toBe(1);
    expect(c.published).toBe(0);
  });

  it("ignores an unknown status instead of inventing a bucket", () => {
    const c = statusCounts([{ id: "1", n: 1, status: "lost" as TenderLot["status"] }]);
    expect(Object.values(c).reduce((a, b) => a + b, 0)).toBe(0);
  });
});

describe("summarize", () => {
  const lots = [
    lot("1", "not_launched"),
    lot("2", "published"),
    lot("3", "under_evaluation"),
    lot("4", "signed"),
    lot("5", "unsuccessful"),
    lot("6", "approved_waiting_signature"),
  ];

  it("in progress excludes not launched, signed and unsuccessful lots", () => {
    expect(summarize(lots, []).inProgress).toBe(3);
    expect(summarize(lots, []).underEvaluation).toBe(1);
  });

  it("urgent counts escalation and overdue, not due or reminder", () => {
    const s = summarize(lots, [alert("2", "escalation", -3), alert("3", "overdue", -1), alert("6", "due", 5), alert("6", "reminder", 30)]);
    expect(s.alerts).toBe(4);
    expect(s.urgent).toBe(2);
  });

  it("J120 expired is a J120 alert with negative days; day 0 is not yet expired", () => {
    const s = summarize(lots, [alert("2", "escalation", -1), alert("3", "due", 0), alert("6", "escalation", -5, "j90")]);
    expect(s.j120Expired).toBe(1);
  });

  it("is all zeros for no data", () => {
    expect(summarize([], [])).toEqual({ lots: 0, inProgress: 0, underEvaluation: 0, alerts: 0, urgent: 0, j120Expired: 0 });
  });
});

describe("pipeline", () => {
  it("keeps the procedure order and scales to the largest step", () => {
    const steps = pipeline([lot("1", "opened"), lot("2", "opened"), lot("3", "signed")]);
    expect(steps.map((s) => s.status)[0]).toBe("published");
    expect(steps.at(-1)?.status).toBe("signed");
    expect(steps.find((s) => s.status === "opened")?.share).toBe(1);
    expect(steps.find((s) => s.status === "signed")?.share).toBe(0.5);
  });

  it("leaves not launched and unsuccessful lots out of the steps", () => {
    const steps = pipeline([lot("1", "not_launched"), lot("2", "unsuccessful")]);
    expect(steps.every((s) => s.count === 0 && s.share === 0)).toBe(true);
  });
});

describe("watchlist", () => {
  it("orders by severity, then the most overdue first, and stops at the limit", () => {
    const list = watchlist([alert("1", "due", 3), alert("2", "escalation", -10), alert("3", "escalation", -40), alert("4", "reminder", 20)], 3);
    expect(list.map((a) => a.lot_id)).toEqual(["3", "2", "1"]);
  });

  it("does not reorder the caller's array", () => {
    const input = [alert("1", "due", 3), alert("2", "escalation", -10)];
    watchlist(input);
    expect(input[0].lot_id).toBe("1");
  });
});

describe("deadlineGauge", () => {
  it.each([
    [-30, 1],
    [0, 1],
    [120, 0],
    [200, 0],
    [60, 0.5],
    [1, 1 - 1 / 120],
  ])("%i days left fills %f", (days, expected) => expect(deadlineGauge(days)).toBeCloseTo(expected));
});

describe("lotNumber", () => {
  it.each([
    ["11", null],
    ["11.2", 2],
    ["4.10", 10],
    ["4.", null],
    ["4.x", null],
  ])("%s gives %s", (id, expected) => expect(lotNumber(id)).toBe(expected));
});
