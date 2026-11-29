import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const CSS = readFileSync(fileURLToPath(new URL("../components/dalila/dalila-assistant.css", import.meta.url)), "utf8");

/** Every selector of every style rule, at any depth (inside @media, @supports and the like); at-rule preludes are left out. */
function selectorsOf(css: string): string[] {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const selectors: string[] = [];
  let prelude = "";
  const stack: ("at" | "rule")[] = [];
  for (const ch of text) {
    if (ch === "{") {
      const head = prelude.trim();
      if (stack.includes("rule")) throw new Error(`nested block inside a rule: ${head}`);
      if (head.startsWith("@")) stack.push("at");
      else {
        if (head === "") throw new Error("a rule without a selector");
        selectors.push(...head.split(",").map((s) => s.trim()));
        stack.push("rule");
      }
      prelude = "";
    } else if (ch === "}") {
      if (stack.pop() === undefined) throw new Error("unbalanced braces");
      prelude = "";
    } else if (ch === ";" && !stack.includes("rule")) {
      prelude = ""; // a statement at-rule such as @import
    } else {
      prelude += ch;
    }
  }
  if (stack.length !== 0) throw new Error("unbalanced braces");
  return selectors;
}

function offending(css: string): string[] {
  return selectorsOf(css).filter((s) => !/^\.dalila-chat(?![\w-])/.test(s) || /\.assistant(?![\w-])/.test(s));
}

describe("dalila-assistant.css", () => {
  it("scopes every selector, inside @media too, under .dalila-chat and never names .assistant", () => {
    const selectors = selectorsOf(CSS);
    expect(selectors.length).toBeGreaterThan(10);
    expect(CSS).toContain("@media");
    expect(offending(CSS)).toEqual([]);
  });

  it("the check bites: an unscoped rule, a rule inside @media, a look-alike root and an .assistant selector are caught", () => {
    expect(offending(".chat-thread { gap: 1rem; }")).toEqual([".chat-thread"]);
    expect(offending("@media (max-width: 1px) { .dalila-chat a, form { color: red; } }")).toEqual(["form"]);
    expect(offending(".dalila-chatter { color: red; }")).toEqual([".dalila-chatter"]);
    expect(offending(".dalila-chat .assistant > form { display: grid; }")).toEqual([".dalila-chat .assistant > form"]);
    expect(offending(".dalila-chat .assistant-chat { color: red; }")).toEqual([]);
  });
});
