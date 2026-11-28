import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import {
  EVENT_STEPS,
  canRecord,
  daysBetween,
  draftTarget,
  lotsOf,
  milestoneRows,
  orderEvents,
  parseStepForm,
  stepError,
  stepRows,
  suggestedStep,
  type FileLot,
  type RecordedEvent,
} from "@/lib/tender-file";

const lot = (over: Partial<FileLot> = {}): FileLot => ({
  id: "11",
  n: 11,
  lot_index: null,
  lot: null,
  reference: null,
  object: null,
  kind: null,
  nature: null,
  status: "opened",
  days_left_to_j120: null,
  board_after_j120: false,
  zone: null,
  governorate: null,
  directorate: null,
  j60: null,
  j90: null,
  j120: null,
  j120_minus_45: null,
  tuneps_insertion: "2026-01-05T00:00:00",
  opening: "2026-02-01T00:00:00",
  sent_for_evaluation: null,
  evaluation_report: null,
  commission_submission: null,
  commission_file_complete: null,
  board_date: null,
  signature_date: null,
  ...over,
});

const form = (values: Record<string, string>) => ({ get: (name: string) => values[name] ?? null });

describe("tender file", () => {
  it("keeps proc_contracts' step order, word for word", () => {
    const contract = readFileSync(
      fileURLToPath(new URL("../../platform/modules/proc_contracts/contract.py", import.meta.url)),
      "utf-8",
    );
    const literal = contract.match(/^Step = Literal\[([^\]]+)\]/m)?.[1] ?? "";
    const steps = [...literal.matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);
    expect(steps).toEqual([...EVENT_STEPS]);
  });

  it("keeps the roles that may record a step equal to the API's", () => {
    const access = readFileSync(fileURLToPath(new URL("../../platform/app/access.py", import.meta.url)), "utf-8");
    const line = access.split("\n").find((l) => l.includes('("POST", "/lots/{lot_id}/events")')) ?? "";
    const roles = [...line.matchAll(/"([a-z_]+)"/g)].map((m) => m[1]).filter((r) => r !== "POST");
    expect(roles.sort()).toEqual(["committee_secretariat", "procurement_officer"]);
    expect(canRecord(["procurement_officer"])).toBe(true);
    expect(canRecord(["director_general"])).toBe(false);
    expect(canRecord([])).toBe(false);
  });

  it("takes the lots of one tender in lot order", () => {
    const all = [lot({ id: "12", n: 12 }), lot({ id: "11.2", lot_index: 2 }), lot({ id: "11.1", lot_index: 1 })];
    expect(lotsOf(all, 11).map((l) => l.id)).toEqual(["11.1", "11.2"]);
    expect(lotsOf(all, 99)).toEqual([]);
  });

  it("marks the first undated step as the one the lot waits for", () => {
    const rows = stepRows(lot());
    expect(rows.map((r) => r.on)).toEqual(["2026-01-05", "2026-02-01", null, null, null, null, null, null]);
    expect(rows.filter((r) => r.next).map((r) => r.step)).toEqual(["sent_for_evaluation"]);
    expect(suggestedStep(lot())).toBe("sent_for_evaluation");
  });

  it("marks nothing as next once the contract is signed or the tender failed", () => {
    expect(stepRows(lot({ status: "signed" })).some((r) => r.next)).toBe(false);
    expect(stepRows(lot({ status: "unsuccessful" })).some((r) => r.next)).toBe(false);
    expect(suggestedStep(lot({ status: "signed" }))).toBe("signature_date");
  });

  it("counts days to each milestone, negative once passed", () => {
    expect(daysBetween("2026-03-01", "2026-03-01")).toBe(0);
    expect(daysBetween("2026-03-01", "2026-03-02")).toBe(1);
    expect(daysBetween("2026-03-02", "2026-03-01")).toBe(-1);
    const rows = milestoneRows(lot({ j120: "2026-06-02T00:00:00", j60: null }), "2026-06-01");
    expect(rows.find((r) => r.key === "j120")).toEqual({ key: "j120", on: "2026-06-02", daysLeft: 1 });
    expect(rows.find((r) => r.key === "j60")).toEqual({ key: "j60", on: null, daysLeft: null });
  });

  it("lists events newest first", () => {
    const e = (id: number, at: string) => ({ id, recorded_at: at }) as RecordedEvent;
    expect(orderEvents([e(1, "2026-03-01T10:00"), e(3, "2026-03-02T09:00"), e(2, "2026-03-01T10:00")]).map((x) => x.id)).toEqual([
      3, 2, 1,
    ]);
  });

  it("uses proc_drafts' target for a tender", () => {
    expect(draftTarget(11)).toBe("tender:11");
  });
});

describe("step form", () => {
  const today = "2026-11-28";
  it("accepts a known step and a past date", () => {
    expect(parseStepForm(form({ lot: "11.2", step: "opening", on: "2026-11-28" }), today)).toEqual({
      ok: true,
      value: { lotId: "11.2", step: "opening", on: "2026-11-28", correction: false, note: null },
    });
  });

  it("refuses an unknown step or lot, a bad date and a future date", () => {
    expect(parseStepForm(form({ lot: "11", step: "award", on: "2026-11-01" }), today)).toEqual({ ok: false, error: "step" });
    expect(parseStepForm(form({ lot: "../x", step: "opening", on: "2026-11-01" }), today)).toEqual({ ok: false, error: "step" });
    expect(parseStepForm(form({ lot: "11", step: "opening", on: "28/11/2026" }), today)).toEqual({ ok: false, error: "date" });
    expect(parseStepForm(form({ lot: "11", step: "opening", on: "2026-11-29" }), today)).toEqual({ ok: false, error: "future" });
  });

  it("needs a note to correct a recorded date", () => {
    expect(parseStepForm(form({ lot: "11", step: "opening", on: "2026-11-01", correction: "true" }), today)).toEqual({
      ok: false,
      error: "note",
    });
    const ok = parseStepForm(form({ lot: "11", step: "opening", on: "2026-11-01", correction: "true", note: " PV " }), today);
    expect(ok).toEqual({ ok: true, value: { lotId: "11", step: "opening", on: "2026-11-01", correction: true, note: "PV" } });
  });

  it("maps the API's refusals", () => {
    expect(stepError(422)).toBe("rejected");
    expect(stepError(403)).toBe("forbidden");
    expect(stepError(401)).toBe("forbidden");
    expect(stepError(409)).toBe("readOnly");
    expect(stepError(503)).toBe("unavailable");
  });
});

describe("tender file messages", () => {
  it("names every step and error in both languages", () => {
    for (const step of EVENT_STEPS) {
      expect(fr.tender.step[step]).toBeTruthy();
      expect(ar.tender.step[step]).toBeTruthy();
    }
    for (const key of Object.keys(fr.tender.errors)) {
      expect(ar.tender.errors[key as keyof typeof ar.tender.errors]).toBeTruthy();
    }
    expect(Object.keys(ar.tender).sort()).toEqual(Object.keys(fr.tender).sort());
  });

  it("says nothing is sent when a step is confirmed", () => {
    expect(fr.tender.confirmExplain).toMatch(/Rien n’est envoyé/);
    expect(ar.tender.confirmExplain).toMatch(/لا يُرسل/);
  });
});
