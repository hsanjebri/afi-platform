import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import { OUTCOMES, ROUTES } from "@/lib/dalila-assistant";

/** The literals of a `Name = Literal[...]` alias in the platform's dalila_assistant models. */
function literal(name: string): string[] {
  const source = readFileSync(resolve(__dirname, "../../platform/modules/dalila_assistant/models.py"), "utf8");
  const match = source.match(new RegExp(`^${name}\\s*=\\s*Literal\\[([\\s\\S]*?)\\]`, "m"));
  if (!match) throw new Error(`${name} not found in models.py`);
  return [...match[1].matchAll(/"([^"]+)"/g)].map((m) => m[1]).sort();
}

describe("the web knows every route and outcome the platform can send", () => {
  it("routes match RouteName", () => {
    expect([...ROUTES].sort()).toEqual(literal("RouteName"));
  });
  it("outcomes match Outcome", () => {
    expect([...OUTCOMES].sort()).toEqual(literal("Outcome"));
  });
});
