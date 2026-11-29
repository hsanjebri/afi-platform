import { describe, expect, it } from "vitest";
import {
  ENTRY_KINDS,
  KIND_FIELDS,
  PHASES,
  canReadRecord,
  canRecordEntry,
  cleanMoney,
  entryDetails,
  entryError,
  parseEntryForm,
  phaseStates,
  releasableGuarantees,
  type RecordedEntry,
} from "@/lib/contract-record";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const TODAY = "2026-11-29";
const form = (fields: Record<string, string>) => ({ get: (k: string) => fields[k] ?? null });

describe("the nine phases on the rail", () => {
  it("are the nine of proc_contracts, in order", () => {
    expect(PHASES).toEqual([
      "planning", "bids", "committee_sessions", "contract", "service_orders",
      "payment_statements", "amendments", "acceptances", "guarantees",
    ]);
  });

  it("tells covered, missing, optional and not-yet-expected phases apart", () => {
    const states = phaseStates({
      phases: PHASES.map((phase, i) => ({ phase, covered: i < 3, source: i < 3 ? "recorded" : "none", entries: i < 3 ? 1 : 0 })),
      missing_phases: ["contract"],
    });
    expect(states.map((s) => s.state)).toEqual([
      "covered", "covered", "covered", "missing", "ahead", "ahead", "optional", "ahead", "ahead",
    ]);
  });
});

describe("who reads and who records (platform/app/access.py)", () => {
  it("reads: procurement officer, secretariat, DG", () => {
    expect(canReadRecord(["director_general"])).toBe(true);
    expect(canReadRecord(["committee_secretariat"])).toBe(true);
    expect(canReadRecord(["finance"])).toBe(false);
  });
  it("records: procurement officer only", () => {
    expect(canRecordEntry(["procurement_officer"])).toBe(true);
    expect(canRecordEntry(["director_general", "committee_secretariat"])).toBe(false);
  });
});

describe("money stays exact (TND, three decimals, never a float)", () => {
  it.each([
    ["12 500,250", "12500.250"],
    ["100000", "100000"],
    ["0.001", "0.001"],
  ])("%s → %s", (raw, out) => {
    expect(cleanMoney(raw)).toBe(out);
  });
  it.each(["0", "-5", "1.2345", "abc", ""])("refuses %s", (raw) => {
    expect(cleanMoney(raw)).toBeNull();
  });
  it("accepts a negative amendment delta only when signed", () => {
    expect(cleanMoney("-1500,5", true)).toBe("-1500.5");
    expect(cleanMoney("-1500,5")).toBeNull();
  });
});

describe("an entry form becomes the API body", () => {
  it("builds a bid with confirmed: true", () => {
    const r = parseEntryForm(form({ lot: "4.2", kind: "bid", on: "2026-11-02", bidder: "Société A", amount_excl_vat: "250 000,000" }), TODAY);
    expect(r).toEqual({
      ok: true,
      lotId: "4.2",
      body: { kind: "bid", on: "2026-11-02", confirmed: true, bidder: "Société A", amount_excl_vat: "250000.000" },
    });
  });

  it("maps statement and amendment numbers to the API's `number`", () => {
    const s = parseEntryForm(form({ lot: "4", kind: "payment_statement", on: "2026-11-02", statement: "interim", statement_number: "3", amount_excl_vat: "1000" }), TODAY);
    expect(s.ok && s.body).toMatchObject({ statement: "interim", number: 3, amount_excl_vat: "1000" });
    const a = parseEntryForm(form({ lot: "4", kind: "amendment", on: "2026-11-02", amendment_number: "1", amount_delta: "-200", days_delta: "-10" }), TODAY);
    expect(a.ok && a.body).toMatchObject({ number: 1, amount_delta: "-200", days_delta: -10 });
  });

  it("sends the reserves flag as a boolean", () => {
    const yes = parseEntryForm(form({ lot: "4", kind: "acceptance", on: "2026-11-02", acceptance: "provisional", with_reserves: "on" }), TODAY);
    const no = parseEntryForm(form({ lot: "4", kind: "acceptance", on: "2026-11-02", acceptance: "final" }), TODAY);
    expect(yes.ok && yes.body.with_reserves).toBe(true);
    expect(no.ok && no.body.with_reserves).toBe(false);
  });

  it.each([
    [{ lot: "4", kind: "nope", on: "2026-11-02" }, "kind"],
    [{ lot: "x", kind: "bid", on: "2026-11-02" }, "kind"],
    [{ lot: "4", kind: "bid", on: "2026-13-40", bidder: "A", amount_excl_vat: "1" }, "date"],
    [{ lot: "4", kind: "bid", on: "2026-12-01", bidder: "A", amount_excl_vat: "1" }, "future"],
    [{ lot: "4", kind: "bid", on: "2026-11-02", amount_excl_vat: "1" }, "field"],
    [{ lot: "4", kind: "bid", on: "2026-11-02", bidder: "A" }, "amount"],
    [{ lot: "4", kind: "bid", on: "2026-11-02", bidder: "A", amount_excl_vat: "0" }, "amount"],
    [{ lot: "4", kind: "committee_session", on: "2026-11-02", body: "parliament" }, "field"],
    [{ lot: "4", kind: "service_order", on: "2026-11-02", order: "start", correction: "true", note: "typo" }, "corrects"],
    [{ lot: "4", kind: "service_order", on: "2026-11-02", order: "start", correction: "true", corrects: "12" }, "note"],
  ] as const)("refuses %j with %s", (fields, error) => {
    expect(parseEntryForm(form(fields), TODAY)).toEqual({ ok: false, error });
  });

  it("a correction names the replaced entry and keeps the note", () => {
    const r = parseEntryForm(form({ lot: "4", kind: "service_order", on: "2026-11-02", order: "stop", correction: "true", corrects: "12", note: "wrong order" }), TODAY);
    expect(r.ok && r.body).toMatchObject({ correction: true, corrects: 12, note: "wrong order" });
  });

  it("today itself is allowed (the fact happened today)", () => {
    expect(parseEntryForm(form({ lot: "4", kind: "service_order", on: TODAY, order: "start" }), TODAY).ok).toBe(true);
  });
});

describe("guarantees that may still be released", () => {
  const e = (id: number, kind: string, extra: Record<string, unknown> = {}, superseded_by: number | null = null): RecordedEntry => ({
    id, entry: { kind: kind as never, on: "2026-10-01", ...extra }, n: 4, lot_label: null, phase: "guarantees",
    trigger: null, recorded_at: "2026-10-01T10:00:00Z", superseded_by,
  });
  it("leaves out released and corrected guarantees", () => {
    const list = [e(1, "guarantee"), e(2, "guarantee"), e(3, "guarantee_release", { of_entry: 1 }), e(4, "guarantee", {}, 9)];
    expect(releasableGuarantees(list).map((g) => g.id)).toEqual([2]);
  });
});

describe("reading an entry back and the API's refusals", () => {
  it("shows only the facts, not the bookkeeping", () => {
    expect(entryDetails({ kind: "bid", on: "2026-11-02", lot_id: "4", recorded_by: "u1", confirmed: true, bidder: "A", amount_excl_vat: "10", note: null }))
      .toEqual([["bidder", "A"], ["amount_excl_vat", "10"]]);
  });
  it.each([[422, "rejected"], [403, "forbidden"], [409, "readOnly"], [500, "unavailable"]] as const)("%i → %s", (s, k) => {
    expect(entryError(s)).toBe(k);
  });
});

describe("every phase, kind and field is named in French and Arabic", () => {
  it("has the labels", () => {
    for (const cat of [fr, ar]) {
      const r = cat.record as unknown as Record<string, Record<string, string>>;
      for (const p of PHASES) expect(r.phase[p]).toBeTruthy();
      for (const k of ENTRY_KINDS) {
        expect(r.kind[k]).toBeTruthy();
        for (const f of KIND_FIELDS[k]) expect(r.field[f.name]).toBeTruthy();
      }
    }
  });
});
