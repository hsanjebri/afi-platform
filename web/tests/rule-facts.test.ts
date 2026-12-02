import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { OFFER_MILESTONES, RULE_FACTS, SHOWN_FACTS } from "@/lib/rule-facts";

const read = (path: string) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), "utf8");
const fact = (key: string) => RULE_FACTS.find((f) => f.key === key)!.value;

/** The `days:` value of one rule in the catalogue, read from its own block. */
function ruleDays(yaml: string, id: string): number {
  const block = yaml.split(/\n\s*- id: /).find((b) => b.startsWith(id + "\n") || b.startsWith(id + "\r"));
  expect(block, `rule ${id} not found`).toBeDefined();
  return Number(/\n\s*days:\s*(\d+)/.exec(block!)![1]);
}

describe("sign-in rule facts match their sources", () => {
  const catalogue = read("../../data/rassed/rules/rules_draft.yaml");

  it("J120 offset is the catalogue's offer_validity_j120 days", () => {
    expect(fact("j120")).toBe(ruleDays(catalogue, "offer_validity_j120"));
  });

  it("the internal evaluation target shows no number: it is not a fact until a person validates it (#62)", () => {
    expect(fact("evaluation")).toBeNull();
    expect(SHOWN_FACTS.map((f) => f.key)).not.toContain("evaluation");
    expect(SHOWN_FACTS.every((f) => typeof f.value === "number")).toBe(true);
  });

  it("the catalogue labels that rule internal, so it cannot be shown as a fact", () => {
    const block = catalogue.split(/\n\s*- id: /).find((b) => b.startsWith("evaluation_target"))!;
    expect(/\n\s*kind:\s*internal/.test(block)).toBe(true);
  });

  it("penalty cap is proc_rules' PENALTY_CAP as a percentage", () => {
    const m = /PENALTY_CAP = Fraction\((\d+), (\d+)\)/.exec(read("../../platform/modules/proc_rules/service.py"));
    expect(m, "PENALTY_CAP not found").not.toBeNull();
    expect(fact("penaltyCap")).toBe((Number(m![1]) / Number(m![2])) * 100);
  });
});

describe("home page dial milestones match the catalogue", () => {
  const catalogue = read("../../data/rassed/rules/rules_draft.yaml");
  const block = catalogue.split(/\n\s*- id: /).find((b) => b.startsWith("offer_validity_j120"))!;
  const listed = /milestones:\s*\{([^}]*)\}/.exec(block);
  const milestones = Object.fromEntries(
    [...(listed?.[1] ?? "").matchAll(/(\w+):\s*(\d+)/g)].map((m) => [m[1], Number(m[2])]),
  );

  it.each(OFFER_MILESTONES.filter((m) => m.key !== "j120"))("$key is day $day in the catalogue", (m) => {
    expect(milestones[m.key]).toBe(m.day);
  });

  it("J120 is the rule's own days, and the milestones are in time order", () => {
    expect(OFFER_MILESTONES.at(-1)!.day).toBe(ruleDays(catalogue, "offer_validity_j120"));
    const days = OFFER_MILESTONES.map((m) => m.day);
    expect([...days].sort((a, b) => a - b)).toEqual(days);
  });
});
