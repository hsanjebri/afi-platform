import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { ALERT_ACTIONS } from "@/lib/alerts";
import {
  INTEGRITY_FLAGS,
  INTEGRITY_RULE_IDS,
  NOT_EVALUATED_REASONS,
  SIGNAL_MILESTONES,
  THRESHOLD_NAMES,
  ackReturnHref,
  flagLabel,
  formatAmount,
  isIntegrity,
  reasonLabel,
  ruleName,
  signalName,
  thresholdLabel,
  type IntegrityView,
} from "@/lib/integrity";

type Messages = Record<string, unknown>;
const load = (l: string): Messages =>
  JSON.parse(readFileSync(fileURLToPath(new URL(`../messages/${l}.json`, import.meta.url)), "utf8"));
const fr = load("fr");
const ar = load("ar");

/** Resolves a key such as "signal.integrity_low_offer" inside the integrity namespace. */
function lookup(messages: Messages, key: string): unknown {
  let node: unknown = messages.integrity;
  for (const part of key.split(".")) node = (node as Messages | undefined)?.[part];
  return node;
}

describe("integrity messages", () => {
  const keys = [
    ...SIGNAL_MILESTONES.map(signalName),
    ...THRESHOLD_NAMES.map(thresholdLabel),
    ...NOT_EVALUATED_REASONS.map(reasonLabel),
    ...INTEGRITY_FLAGS.map(flagLabel),
    ...INTEGRITY_RULE_IDS.map(ruleName),
    "signal.unknown",
    "threshold.unknown",
    "reason.unknown",
    "flag.unknown",
    "rule.unknown",
  ];

  it("name every signal, threshold name, reason and flag the back end can emit, in French and Arabic", () => {
    for (const m of [fr, ar]) for (const k of keys) expect(typeof lookup(m, k), k).toBe("string");
  });

  it("include every reason of the plan, rule_invalid among them", () => {
    expect(NOT_EVALUATED_REASONS).toHaveLength(12);
    expect(NOT_EVALUATED_REASONS).toContain("rule_invalid");
  });

  it("write the Arabic strings in Arabic script", () => {
    for (const k of keys) expect(lookup(ar, k) as string).toMatch(/[؀-ۿ]/);
  });

  it("carry the page texts and the history action in both languages", () => {
    for (const m of [fr, ar]) {
      for (const k of ["title", "lede", "notAccusation", "restricted", "coverage.title", "planLine", "lot"]) {
        expect(lookup(m, k), k).toBeTruthy();
      }
      const alerts = m.alerts as Messages;
      expect(alerts.integrityLink).toBeTruthy();
      expect((alerts.action as Messages).evidence_changed).toBeTruthy();
    }
    expect(ALERT_ACTIONS).toContain("evidence_changed");
  });

  it("fall back to the unknown key for a value the back end does not list", () => {
    expect(signalName("x")).toBe("signal.unknown");
    expect(thresholdLabel("x")).toBe("threshold.unknown");
    expect(reasonLabel("x")).toBe("reason.unknown");
    expect(flagLabel("x")).toBe("flag.unknown");
  });
});

describe("formatAmount", () => {
  it("keeps every digit of a decimal string", () => {
    const digits = (s: string) => s.replace(/\D/g, "");
    for (const v of ["9007199254740993.123456789", "12345678901234567890", "0.10", "1000", "999999.999"]) {
      expect(digits(formatAmount(v, "fr")), v).toBe(digits(v));
      expect(digits(formatAmount(v, "ar")), v).toBe(digits(v));
    }
  });

  it("groups thousands and keeps the decimals as received", () => {
    expect(formatAmount("1234567.50", "fr")).toBe("1 234 567,50");
    expect(formatAmount("1234567.50", "ar")).toBe("1,234,567.50");
    expect(formatAmount("-12", "fr")).toBe("-12");
  });

  it("returns a value that is not a plain decimal unchanged", () => {
    expect(formatAmount("n/a", "fr")).toBe("n/a");
    expect(formatAmount("1e3", "fr")).toBe("1e3");
  });
});

describe("ackReturnHref", () => {
  it("returns to the integrity page for integrity", () => {
    expect(ackReturnHref("integrity", "open", null)).toBe("/rassed/alerts/integrite");
    expect(ackReturnHref("integrity", "resolved", "due")).toBe("/rassed/alerts/integrite");
  });

  it("returns to the register for anything else, including a hostile value", () => {
    for (const v of ["alerts", "//evil", "https://evil.example", "/rassed/alerts/integrite", "", null, undefined, 3]) {
      expect(ackReturnHref(v, "open", null), String(v)).toBe("/rassed/alerts");
    }
    expect(ackReturnHref("//evil", "resolved", "due")).toBe("/rassed/alerts?view=resolved&level=due");
  });
});

describe("family", () => {
  it("reads an absent family as a deadline", () => {
    expect(isIntegrity({})).toBe(false);
    expect(isIntegrity({ family: "deadline" })).toBe(false);
    expect(isIntegrity({ family: "integrity" })).toBe(true);
  });

  it("types a view fixture of the plan's shape", () => {
    const view: IntegrityView = { alerts: [], coverage: [], as_of: "2026-01-01" };
    expect(view.coverage).toEqual([]);
  });
});
