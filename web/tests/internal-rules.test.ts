import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  INTERNAL_DECIDERS,
  MAX_REASON_LENGTH,
  canDecide,
  decisionError,
  decisionRequest,
  statusKey,
} from "@/lib/internal-rules";

const read = (path: string) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), "utf8");
const FP = "a".repeat(64);

describe("decision requests match the API routes", () => {
  it("validate carries the reviewed fingerprint and the trimmed reason only", () => {
    expect(decisionRequest("validate", "  Relue  ", FP)).toEqual({ path: "validate", body: { fingerprint: FP, reason: "Relue" } });
  });
  it("deactivate and undo carry the reason only", () => {
    expect(decisionRequest("deactivate", "Retrait")).toEqual({ path: "deactivate", body: { reason: "Retrait" } });
    expect(decisionRequest("undo", "Erreur", FP)).toEqual({ path: "undo", body: { reason: "Erreur" } });
  });
  it("refuses an empty reason, a too long one, and a bad fingerprint", () => {
    expect(decisionRequest("undo", "   ")).toBeNull();
    expect(decisionRequest("undo", "x".repeat(MAX_REASON_LENGTH))).not.toBeNull();
    expect(decisionRequest("undo", "x".repeat(MAX_REASON_LENGTH + 1))).toBeNull();
    expect(decisionRequest("validate", "ok")).toBeNull();
    expect(decisionRequest("validate", "ok", "ABC")).toBeNull();
    expect(decisionRequest("validate", "ok", "A".repeat(64))).toBeNull();
  });
  it("never sends who decides: the server takes it from the session", () => {
    const body = decisionRequest("validate", "ok", FP)!.body;
    expect(Object.keys(body).sort()).toEqual(["fingerprint", "reason"]);
  });
});

describe("refusals", () => {
  it.each([
    [403, "forbidden"],
    [401, "forbidden"],
    [404, "unknownRule"],
    [409, "conflict"],
    [422, "invalid"],
    [503, "unavailable"],
    [0, "unavailable"],
  ])("status %i is %s", (status, expected) => {
    expect(decisionError(status)).toBe(expected);
  });
});

describe("state labels fail closed", () => {
  it("review needed is never shown as active", () => {
    expect(statusKey({ status: "active", review_needed: true })).toBe("reviewNeeded");
    expect(statusKey({ status: "inactive", review_needed: true })).toBe("reviewNeeded");
  });
  it("only an active status is active; anything unknown is inactive", () => {
    expect(statusKey({ status: "active", review_needed: false })).toBe("active");
    expect(statusKey({ status: "to_confirm", review_needed: false })).toBe("inactive");
    expect(statusKey({ status: "inactive_until_afi_note", review_needed: false })).toBe("inactive");
  });
});

describe("roles", () => {
  it("deciders equal INTERNAL_ROLES in proc_rules and the API permission table", () => {
    const rules = read("../../platform/modules/proc_rules/internal.py");
    const m = /INTERNAL_ROLES = frozenset\(\{([^}]*)\}\)/.exec(rules)!;
    const roles = [...m[1].matchAll(/"(\w+)"/g)].map((x) => x[1]).sort();
    expect([...INTERNAL_DECIDERS].sort()).toEqual(roles);
    const access = read("../../platform/app/access.py");
    const a = /INTERNAL_RULE_DECIDERS[^=]*=\s*frozenset\(\{([^}]*)\}\)/.exec(access)!;
    expect([...a[1].matchAll(/"(\w+)"/g)].map((x) => x[1]).sort()).toEqual(roles);
  });
  it("only deciders may decide", () => {
    expect(canDecide(["legal_admin"])).toBe(true);
    expect(canDecide(["director_general", "finance"])).toBe(true);
    expect(canDecide(["procurement_officer", "technical"])).toBe(false);
    expect(canDecide([])).toBe(false);
  });
});

describe("messages", () => {
  const fr = JSON.parse(read("../messages/fr.json"));
  const ar = JSON.parse(read("../messages/ar.json"));
  const keys = (o: unknown, p = ""): string[] =>
    o && typeof o === "object" ? Object.entries(o).flatMap(([k, v]) => keys(v, `${p}${k}.`)) : [p];
  it("French and Arabic have the same keys", () => {
    expect(keys(ar.internalRules).sort()).toEqual(keys(fr.internalRules).sort());
    expect(ar.rassedNav.rules).toBeTruthy();
  });
  it("every error and status the code can produce has a text", () => {
    for (const k of ["invalid", "forbidden", "unknownRule", "conflict", "unavailable"]) expect(fr.internalRules.errors[k]).toBeTruthy();
    for (const k of ["active", "inactive", "reviewNeeded"]) expect(fr.internalRules.status[k]).toBeTruthy();
  });
});
