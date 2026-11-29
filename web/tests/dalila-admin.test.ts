import { describe, expect, it } from "vitest";
import {
  ANSWER_MAX,
  KEYWORDS_MAX,
  KEYWORD_MAX,
  QUESTION_MAX,
  TABS,
  canManageKeys,
  canUseConsole,
  checkEdit,
  errorForStatus,
  keyState,
  maskKey,
  parseKeywords,
  parseOrigins,
  parseTab,
  reasonOf,
  remaining,
  type SiteKey,
} from "@/lib/dalila-admin";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const ok = { entryId: "12", question: "Q", answer: "A", keywords: [] as string[] };

describe("checkEdit limits", () => {
  it("accepts the maximum and refuses one more, for every field", () => {
    expect(checkEdit({ ...ok, question: "q".repeat(QUESTION_MAX) }).ok).toBe(true);
    expect(checkEdit({ ...ok, question: "q".repeat(QUESTION_MAX + 1) })).toEqual({ ok: false, reason: "too_long" });
    expect(checkEdit({ ...ok, answer: "a".repeat(ANSWER_MAX) }).ok).toBe(true);
    expect(checkEdit({ ...ok, answer: "a".repeat(ANSWER_MAX + 1) })).toEqual({ ok: false, reason: "too_long" });
    expect(checkEdit({ ...ok, keywords: Array(KEYWORDS_MAX).fill("k") }).ok).toBe(true);
    expect(checkEdit({ ...ok, keywords: Array(KEYWORDS_MAX + 1).fill("k") }).ok).toBe(false);
    expect(checkEdit({ ...ok, keywords: ["k".repeat(KEYWORD_MAX)] }).ok).toBe(true);
    expect(checkEdit({ ...ok, keywords: ["k".repeat(KEYWORD_MAX + 1)] }).ok).toBe(false);
  });
  it("refuses blank text and a non numeric entry id", () => {
    expect(checkEdit({ ...ok, question: "  " })).toEqual({ ok: false, reason: "empty" });
    expect(checkEdit({ ...ok, answer: "" })).toEqual({ ok: false, reason: "empty" });
    expect(checkEdit({ ...ok, entryId: "x1" })).toEqual({ ok: false, reason: "unknown_entry" });
  });
  it("pins the limits the API enforces", () => {
    expect([QUESTION_MAX, ANSWER_MAX, KEYWORDS_MAX, KEYWORD_MAX]).toEqual([300, 4000, 20, 50]);
  });
  it("counts what is left under a limit", () => {
    expect(remaining(" ab ", 5)).toBe(3);
    expect(remaining("abcdefg", 5)).toBe(-2);
  });
});

describe("parsing and masking", () => {
  it("reads keywords and origins one per line or comma separated", () => {
    expect(parseKeywords("a, b\n\n c ،d")).toEqual(["a", "b", "c", "d"]);
    expect(parseOrigins("https://a.tn\n https://b.tn,,")).toEqual(["https://a.tn", "https://b.tn"]);
  });
  it("never shows a character of the secret", () => {
    expect(maskKey("dlw_abcdef123456_SECRETVALUE")).toBe("dlw_abcdef123456_••••••••");
    expect(maskKey("garbage")).toBe("••••");
    expect(maskKey("dlw_abcdef123456_SECRETVALUE")).not.toContain("SECRET");
  });
  it("opens the first tab for an unknown one", () => {
    expect(parseTab("channels")).toBe("channels");
    expect(parseTab("nope")).toBe("learning");
    expect(parseTab(undefined)).toBe("learning");
    expect(parseTab(["urls", "x"])).toBe("urls");
  });
  it("reads refusal reasons and statuses", () => {
    expect(reasonOf({ detail: { reason: "personal_data" } })).toBe("personal_data");
    expect(reasonOf({ detail: { reason: "made_up" } })).toBeNull();
    expect(reasonOf(null)).toBeNull();
    expect(errorForStatus(403)).toBe("forbidden");
    expect(errorForStatus(502)).toBe("unavailable");
    expect(errorForStatus(0)).toBe("unavailable");
    expect(errorForStatus(404)).toBe("unknown");
  });
  it("tells an active key from a revoked one", () => {
    const key = { revoked_at: null } as SiteKey;
    expect(keyState(key)).toBe("active");
    expect(keyState({ ...key, revoked_at: "2026-11-29T10:00:00Z" })).toBe("revoked");
  });
});

describe("who sees what", () => {
  it("lets agents and Dalila admins in, only admins manage keys", () => {
    expect(canUseConsole(["afi_agent"])).toBe(true);
    expect(canUseConsole(["dalila_admin"])).toBe(true);
    expect(canUseConsole([])).toBe(false);
    expect(canManageKeys(["afi_agent"])).toBe(false);
    expect(canManageKeys(["dalila_admin"])).toBe(true);
  });
});

function keys(tree: unknown, prefix = ""): string[] {
  return Object.entries(tree as Record<string, unknown>).flatMap(([k, v]) =>
    typeof v === "object" && v !== null ? keys(v, `${prefix}${k}.`) : [`${prefix}${k}`],
  );
}

describe("messages", () => {
  it("has the same keys in French and Arabic, and a label for every tab", () => {
    expect(keys(ar.dalilaAdmin).sort()).toEqual(keys(fr.dalilaAdmin).sort());
    for (const tab of TABS) expect((fr.dalilaAdmin.tabs as Record<string, string>)[tab]).toBeTruthy();
    expect(fr.dalilaNav.admin).toBeTruthy();
    expect(ar.dalilaNav.admin).toBeTruthy();
  });
  it("has a message for every refusal reason", () => {
    for (const reason of ["personal_data", "empty", "too_long", "invalid_actor", "unknown_entry", "unknown_edit",
      "already_undone", "forbidden", "unavailable", "unknown"]) {
      expect((fr.dalilaAdmin.errors as Record<string, string>)[reason]).toBeTruthy();
    }
  });
});
