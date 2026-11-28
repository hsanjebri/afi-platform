import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import { basisKey, flagKey, labelKey, type Flag, type Label, type VersionBasis } from "@/lib/assistant";

const LABELS: Label[] = ["legal", "contractual", "internal", "recommendation"];
const FLAGS: Flag[] = ["to_confirm", "inactive", "fictitious", "simulated", "boundary"];
const BASES: VersionBasis[] = ["confirmed", "corpus_unconfirmed", "not_loaded"];
const STATUSES = ["active", "to_confirm", "inactive"];
const ERRORS = ["invalid", "forbidden", "unavailable", "tooLong"];
const BLOCK = [
  "title", "lede", "question", "questionHint", "questionCount", "tender", "lot", "submit", "facts", "sources",
  "article", "version", "effective", "conflicts", "conflictBetween", "notes", "notesUnavailable", "fictitious",
  "notAllowed", "humansDecide",
];

const wanted = [
  ...BLOCK,
  ...LABELS.map(labelKey),
  ...FLAGS.map(flagKey),
  ...BASES.map(basisKey),
  ...STATUSES.map((s) => `ruleStatus.${s}`),
  ...ERRORS.map((e) => `errors.${e}`),
];

function lookup(tree: unknown, path: string): unknown {
  return path.split(".").reduce<unknown>((node, k) => (node as Record<string, unknown> | undefined)?.[k], tree);
}

describe.each([
  ["fr", fr],
  ["ar", ar],
])("assistant messages (%s)", (name, catalogue) => {
  const assistant = (catalogue as Record<string, unknown>).assistant;

  it.each(wanted)("has assistant.%s", (key) => {
    const value = lookup(assistant, key);
    expect(typeof value).toBe("string");
    expect((value as string).trim()).not.toBe("");
    if (name === "ar") expect(value).toMatch(/\p{Script=Arabic}/u);
  });

  it("has rassedNav.legal", () => {
    expect(typeof lookup(catalogue, "rassedNav.legal")).toBe("string");
  });
});
