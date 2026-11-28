import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  ACKNOWLEDGE_ROLES,
  ALERT_ACTIONS,
  ALERT_STATUSES,
  NOTE_MAX,
  acknowledgeError,
  actor,
  canAcknowledge,
  cleanNote,
  inView,
  parseId,
  parseLevel,
  parseView,
  register,
  registerHref,
  tally,
  tone,
  type AlertHistoryEntry,
  type StoredAlert,
} from "@/lib/alerts";
import { LEVELS } from "@/lib/dashboard";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

let nextId = 1;
const stored = (over: Partial<StoredAlert> = {}): StoredAlert => ({
  id: nextId++,
  alert_key: "11:j120",
  lot_id: "11",
  n: 11,
  milestone: "j120",
  level: "due",
  due: "2026-12-01",
  days_left: 3,
  rule_id: "afi.j120",
  kind: "contractual",
  rule_status: "active",
  source: "AFI",
  message: "",
  audience: ["procurement_officer"],
  flags: [],
  legal_reference: null,
  status: "new",
  first_raised_at: "2026-11-20T07:00:00Z",
  last_seen_at: "2026-11-28T07:00:00Z",
  resolved_at: null,
  ...over,
});

const entry = (by: string | null, action: AlertHistoryEntry["action"] = "acknowledged"): AlertHistoryEntry => ({
  id: 1,
  alert_id: 1,
  at: "2026-11-28T09:00:00Z",
  action,
  by,
  note: null,
});

const root = fileURLToPath(new URL("../..", import.meta.url));

describe("who may acknowledge", () => {
  it("matches the API's permission table for the acknowledge route", () => {
    const policy = readFileSync(`${root}platform/app/access.py`, "utf8");
    const line = policy.split("\n").find((l) => l.includes('("POST", "/alerts/{alert_id}/acknowledge")'));
    expect(line, "acknowledge route missing from platform/app/access.py").toBeDefined();
    // only the role names are lower-case words in quotes; the method and the path are not
    const roles = [...line!.matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);
    expect([...ACKNOWLEDGE_ROLES].sort()).toEqual(roles.sort());
  });

  it("allows the procurement officer and the Director General only", () => {
    expect(canAcknowledge(["procurement_officer"])).toBe(true);
    expect(canAcknowledge(["director_general"])).toBe(true);
    expect(canAcknowledge(["finance", "director_general"])).toBe(true);
    expect(canAcknowledge(["committee_secretariat"])).toBe(false);
    expect(canAcknowledge(["super_admin"])).toBe(false);
    expect(canAcknowledge([])).toBe(false);
  });
});

describe("query parsing", () => {
  it("falls back to open alerts for an unknown view", () => {
    expect(parseView("resolved")).toBe("resolved");
    expect(parseView("open")).toBe("open");
    expect(parseView("all")).toBe("open");
    expect(parseView(undefined)).toBe("open");
    expect(parseView(["resolved"])).toBe("open");
  });

  it("accepts only known levels", () => {
    for (const l of LEVELS) expect(parseLevel(l)).toBe(l);
    expect(parseLevel("critical")).toBeNull();
    expect(parseLevel("")).toBeNull();
    expect(parseLevel(undefined)).toBeNull();
  });

  it("accepts only positive integer ids", () => {
    expect(parseId("1")).toBe(1);
    expect(parseId("4821")).toBe(4821);
    expect(parseId("0")).toBeNull();
    expect(parseId("-3")).toBeNull();
    expect(parseId("07")).toBeNull();
    expect(parseId("1.5")).toBeNull();
    expect(parseId("12345678901")).toBeNull();
    expect(parseId("1; drop")).toBeNull();
    expect(parseId(undefined)).toBeNull();
    expect(parseId(["3"])).toBeNull();
  });
});

describe("views and counts", () => {
  const alerts = [
    stored({ status: "new", level: "escalation" }),
    stored({ status: "new", level: "reminder" }),
    stored({ status: "acknowledged", level: "overdue" }),
    stored({ status: "resolved", level: "escalation", resolved_at: "2026-11-25T07:00:00Z" }),
  ];

  it("puts new and acknowledged alerts in the open view, resolved ones apart", () => {
    expect(alerts.filter((a) => inView(a, "open")).map((a) => a.status)).toEqual(["new", "new", "acknowledged"]);
    expect(alerts.filter((a) => inView(a, "resolved")).map((a) => a.status)).toEqual(["resolved"]);
  });

  it("counts open alerts by level and leaves resolved ones out of the urgent count", () => {
    const t = tally(alerts);
    expect(t.open).toBe(3);
    expect(t.resolved).toBe(1);
    expect(t.toAcknowledge).toBe(2);
    expect(t.urgent).toBe(2);
    expect(t.byLevel).toEqual({ escalation: 1, overdue: 1, due: 0, reminder: 1 });
  });

  it("counts nothing in an empty register", () => {
    expect(tally([])).toEqual({ open: 0, resolved: 0, toAcknowledge: 0, urgent: 0, byLevel: { escalation: 0, overdue: 0, due: 0, reminder: 0 } });
  });
});

describe("register order", () => {
  it("lists alerts by level, then the most overdue or nearest deadline", () => {
    const b = stored({ status: "new", level: "reminder", days_left: 40 });
    const c = stored({ status: "new", level: "overdue", days_left: -1 });
    const d = stored({ status: "new", level: "overdue", days_left: -5 });
    const e = stored({ status: "new", level: "escalation", days_left: 2 });
    const f = stored({ status: "new", level: "due", days_left: 0 });
    expect(register([b, c, d, e, f], "open", null).map((x) => x.id)).toEqual([e.id, d.id, c.id, f.id, b.id]);
  });

  it("keeps an acknowledged alert in its place", () => {
    const first = stored({ level: "escalation", days_left: -9 });
    const second = stored({ level: "escalation", days_left: -3 });
    const before = register([first, second], "open", null).map((x) => x.id);
    const after = register([{ ...first, status: "acknowledged" }, second], "open", null).map((x) => x.id);
    expect(after).toEqual(before);
  });

  it("keeps the order stable for equal alerts", () => {
    const a = stored({ days_left: 3 });
    const b = stored({ days_left: 3 });
    expect(register([b, a], "open", null).map((x) => x.id)).toEqual([a.id, b.id]);
  });

  it("filters by level", () => {
    const a = stored({ level: "due" });
    const b = stored({ level: "reminder" });
    expect(register([a, b], "open", "reminder")).toEqual([b]);
  });

  it("lists closed alerts most recently closed first", () => {
    const old = stored({ status: "resolved", resolved_at: "2026-11-01T07:00:00Z" });
    const recent = stored({ status: "resolved", resolved_at: "2026-11-27T07:00:00Z" });
    const open = stored({ status: "new" });
    expect(register([old, open, recent], "resolved", null).map((x) => x.id)).toEqual([recent.id, old.id]);
  });

  it("does not reorder the array it is given", () => {
    const input = [stored({ level: "reminder" }), stored({ level: "escalation" })];
    const before = input.map((x) => x.id);
    register(input, "open", null);
    expect(input.map((x) => x.id)).toEqual(before);
  });
});

describe("labels", () => {
  it("colours escalation and overdue as critical, due as watch, reminder as info", () => {
    expect(tone("escalation")).toBe("critical");
    expect(tone("overdue")).toBe("critical");
    expect(tone("due")).toBe("watch");
    expect(tone("reminder")).toBe("info");
  });

  it("names who wrote a history entry", () => {
    expect(actor(entry(null, "raised"), "u1")).toBe("system");
    expect(actor(entry("u1"), "u1")).toBe("you");
    expect(actor(entry("u2"), "u1")).toBe("staff");
  });

  it("maps every refusal of an acknowledgement to a message", () => {
    expect(acknowledgeError(401)).toBe("signedOut");
    expect(acknowledgeError(403)).toBe("forbidden");
    expect(acknowledgeError(404)).toBe("notFound");
    expect(acknowledgeError(409)).toBe("conflict");
    expect(acknowledgeError(0)).toBe("unavailable");
    expect(acknowledgeError(500)).toBe("unavailable");
    expect(acknowledgeError(422)).toBe("unavailable");
  });
});

describe("register links", () => {
  it("keeps only what is set", () => {
    expect(registerHref("open", null)).toBe("/rassed/alerts");
    expect(registerHref("resolved", null)).toBe("/rassed/alerts?view=resolved");
    expect(registerHref("open", "overdue")).toBe("/rassed/alerts?level=overdue");
    expect(registerHref("open", "due", 12)).toBe("/rassed/alerts?level=due&open=12");
    expect(registerHref("resolved", null, 3)).toBe("/rassed/alerts?view=resolved&open=3");
  });
});

describe("acknowledgement note", () => {
  it("is trimmed, and absent when empty", () => {
    expect(cleanNote("  relance faite  ")).toBe("relance faite");
    expect(cleanNote("   ")).toBeNull();
    expect(cleanNote("")).toBeNull();
    expect(cleanNote(null)).toBeNull();
  });

  it(`is capped at ${NOTE_MAX} characters`, () => {
    expect(cleanNote("a".repeat(NOTE_MAX))).toHaveLength(NOTE_MAX);
    expect(cleanNote("a".repeat(NOTE_MAX + 1))).toHaveLength(NOTE_MAX);
  });
});

describe("messages", () => {
  it("name every status action and level the register can show, in French and Arabic", () => {
    for (const m of [fr, ar]) {
      for (const a of ALERT_ACTIONS) expect(m.alerts.action[a]).toBeTruthy();
      for (const l of LEVELS) expect(m.level[l]).toBeTruthy();
      for (const v of ["open", "resolved"] as const) expect(m.alerts.view[v]).toBeTruthy();
    }
    expect(ALERT_STATUSES).toEqual(["new", "acknowledged", "resolved"]);
  });
});
