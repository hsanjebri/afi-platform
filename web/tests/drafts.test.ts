import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import {
  DRAFT_ACTIONS,
  DRAFT_KINDS,
  DRAFT_STATUSES,
  EDITABLE_FIELDS,
  EDITOR_ROLES,
  MAX_TEXT_LENGTH,
  VALIDATOR_ROLES,
  canDecide,
  canEdit,
  changedFields,
  cleanNote,
  computedEntries,
  draftError,
  isPreparable,
  parseDraftId,
  parseStatusFilter,
  parseTarget,
  targetHref,
  valueLines,
} from "@/lib/drafts";

const contract = readFileSync(fileURLToPath(new URL("../../platform/modules/proc_drafts/contract.py", import.meta.url)), "utf-8");
const words = (s: string) => [...s.matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);
const literal = (name: string) => words(contract.match(new RegExp(`^${name} = Literal\\[([^\\]]+)\\]`, "m"))?.[1] ?? "");
const frozen = (name: string) => words(contract.match(new RegExp(`^${name} = frozenset\\(\\{([^}]+)\\}\\)`, "m"))?.[1] ?? "").sort();
const form = (values: Record<string, string>) => ({ get: (k: string) => (k in values ? values[k] : null) });

describe("drafts mirror proc_drafts", () => {
  it("has the same kinds, statuses and actions", () => {
    expect(literal("DraftKind")).toEqual([...DRAFT_KINDS]);
    expect(literal("DraftStatus")).toEqual([...DRAFT_STATUSES]);
    expect(literal("DraftAction")).toEqual([...DRAFT_ACTIONS]);
  });

  it("has the same editable fields per kind", () => {
    for (const kind of DRAFT_KINDS) {
      const line = contract.split("\n").find((l) => l.trim().startsWith(`"${kind}": frozenset(`)) ?? "";
      expect(words(line.split("frozenset(")[1] ?? "").sort()).toEqual([...EDITABLE_FIELDS[kind]].sort());
    }
  });

  it("has the same editor and validator roles, and the same text limit", () => {
    expect(frozen("EDITOR_ROLES")).toEqual([...EDITOR_ROLES].sort());
    expect(frozen("VALIDATOR_ROLES")).toEqual([...VALIDATOR_ROLES].sort());
    expect(contract).toMatch(new RegExp(`MAX_TEXT_LENGTH = ${MAX_TEXT_LENGTH}\\b`));
  });

  it("decides who sees the forms", () => {
    expect(canEdit(["committee_secretariat"])).toBe(true);
    expect(canDecide(["committee_secretariat"])).toBe(false);
    expect(canDecide(["director_general"])).toBe(true);
    expect(canEdit(["finance"])).toBe(false);
  });
});

describe("drafts screen helpers", () => {
  it("reads the status filter and the draft id", () => {
    expect(parseStatusFilter(undefined)).toBe("pending");
    expect(parseStatusFilter("validated")).toBe("validated");
    expect(parseStatusFilter("all")).toBe("all");
    expect(parseStatusFilter("drop")).toBe("pending");
    expect(parseDraftId("12")).toBe(12);
    expect(parseDraftId("0")).toBeNull();
    expect(parseDraftId("1;x")).toBeNull();
  });

  it("links a target to its screen", () => {
    expect(targetHref(parseTarget("tender:11"))).toBe("/rassed/ao/11");
    expect(targetHref(parseTarget("alert:4"))).toBe("/rassed/alerts");
    expect(targetHref(parseTarget("contract:S-01"))).toBe("/rassed/execution?ref=S-01");
    expect(parseTarget("tender:abc")).toBeNull();
    expect(parseTarget("contract:../x")).toBeNull();
    expect(targetHref(null)).toBeNull();
  });

  it("shows computed facts apart from the wording and the internal keys", () => {
    const entries = computedEntries({ kind: "opening_minutes", fields: { tender_n: 11, observations: "x", _lots: [] } });
    expect(entries.map(([k]) => k)).toEqual(["tender_n"]);
  });

  it("writes values as short lines", () => {
    expect(valueLines(null)).toEqual([]);
    expect(valueLines("")).toEqual([]);
    expect(valueLines(3)).toEqual(["3"]);
    expect(valueLines(true)).toEqual(["✓"]);
    expect(valueLines({ rule_id: "r1", due: null, kind: "legal" })).toEqual(["rule_id: r1 · kind: legal"]);
    expect(valueLines([{ id: "11.1", opening: "2026-03-01" }, "a"])).toEqual(["id: 11.1 · opening: 2026-03-01", "a"]);
  });

  it("shows an alert by its message, not its raw fields", () => {
    const alert = { due: "2026-03-17", lot: "AO 1", level: "escalation", message: " AO 1 : validité des offres expirée ", days_left: -72 };
    expect(valueLines([alert])).toEqual(["AO 1 : validité des offres expirée"]);
    expect(valueLines({ lot: "AO 1", text: "offres expirées", label: "recommandation" })).toEqual(["AO 1 : offres expirées"]);
    expect(valueLines({ lot: "AO 2", j120: "2026-09-19", risk_display: "100 % (constaté)", step: "signature" })).toEqual([
      "AO 2 · 100 % (constaté) · J120 19/09/2026",
    ]);
    expect(valueLines({ message: "  ", kind: "legal" })).toEqual(["message:    · kind: legal"]);
  });

  it("sends only the wording that changed, and refuses too long or no change", () => {
    const draft = { kind: "reminder_letter" as const, fields: { recipient: "M. X", subject: "Relance", extra_paragraph: null } };
    expect(changedFields(draft, form({ "field:recipient": " M. X ", "field:subject": "Relance AO 11", "field:extra_paragraph": "" }))).toEqual({
      ok: true,
      changes: { subject: "Relance AO 11" },
    });
    expect(changedFields(draft, form({ "field:recipient": "M. X" }))).toEqual({ ok: false, error: "noChange" });
    expect(changedFields(draft, form({ "field:subject": "x".repeat(MAX_TEXT_LENGTH + 1) }))).toEqual({ ok: false, error: "tooLong" });
    expect(changedFields(draft, form({ "field:days_left": "1" }))).toEqual({ ok: false, error: "noChange" });
  });

  it("maps refusals and cleans notes", () => {
    expect(draftError(422)).toBe("rejected");
    expect(draftError(409)).toBe("rejected");
    expect(draftError(403)).toBe("forbidden");
    expect(draftError(404)).toBe("notFound");
    expect(draftError(0)).toBe("unavailable");
    expect(cleanNote("  ")).toBeNull();
    expect(cleanNote(" ok ")).toBe("ok");
    expect(isPreparable("opening_minutes")).toBe(true);
    expect(isPreparable("penalty_letter")).toBe(false);
  });
});

describe("drafts messages", () => {
  it("names every kind, status, action and editable field in both languages", () => {
    for (const cat of [fr, ar]) {
      for (const k of DRAFT_KINDS) expect(cat.drafts.kind[k]).toBeTruthy();
      for (const s of DRAFT_STATUSES) expect(cat.drafts.status[s]).toBeTruthy();
      for (const a of DRAFT_ACTIONS) expect(cat.drafts.action[a]).toBeTruthy();
      for (const k of DRAFT_KINDS) for (const f of EDITABLE_FIELDS[k]) expect(cat.drafts.field[f as keyof typeof cat.drafts.field]).toBeTruthy();
    }
    expect(Object.keys(ar.drafts).sort()).toEqual(Object.keys(fr.drafts).sort());
  });

  it("keeps the label « projet à valider » and says nothing is sent", () => {
    expect(contract).toContain(`DRAFT_LABEL = "${fr.drafts.status.pending}"`);
    expect(fr.drafts.nothingSent).toMatch(/Rien n’est envoyé/);
    expect(ar.drafts.nothingSent).toMatch(/لا يُرسل/);
  });
});
