import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const PAGE = readFileSync(resolve(__dirname, "../../widget/test-page/index.html"), "utf8");
const SCRIPT = readFileSync(resolve(__dirname, "../public/widget.js"), "utf8");

const CLASS_NAMES = [
  "dw-launcher",
  "dw-panel",
  "dw-messages",
  "dw-message",
  "dw-badge",
  "dw-sources",
  "dw-followups",
  "dw-form",
  "dw-input",
  "dw-send",
  "dw-error",
];

describe("widget test page", () => {
  it("has exactly one script tag, ending in /widget.js", () => {
    const tags = PAGE.match(/<script\b[^>]*>/gi) ?? [];
    expect(tags).toHaveLength(1);
    expect(tags[0]).toMatch(/src="[^"]*\/widget\.js"/);
  });

  it("carries the placeholder key and an api attribute, no real key", () => {
    expect(PAGE).toContain('data-key="REPLACE_WITH_ISSUED_KEY"');
    expect(PAGE).toMatch(/data-api="http[^"]+"/);
    expect(PAGE).not.toMatch(/dlw_[A-Za-z0-9]/);
  });

  it("has hostile global CSS including a rule on dalila-widget", () => {
    for (const selector of [":root", "*", "div", "button", "input"]) {
      expect(PAGE).toContain(`${selector} {`);
    }
    expect(PAGE).toMatch(/dalila-widget\s*\{[^}]*display:\s*none\s*!important/);
    expect(PAGE).toMatch(/body\s*\{[^}]*direction:\s*rtl/);
    expect(PAGE).toContain("!important");
  });

  it("calls setContext for each language and a zone", () => {
    for (const lang of ["fr", "ar", "en"]) {
      expect(PAGE).toContain(`Dalila.setContext({ language: '${lang}' })`);
    }
    expect(PAGE).toMatch(/Dalila\.setContext\(\{ zone: \d+ \}\)/);
  });

  it.each(CLASS_NAMES)("page carries class %s and widget.js uses it", (name) => {
    expect(PAGE).toMatch(new RegExp(`class="[^"]*\\b${name}\\b`));
    expect(SCRIPT).toContain(name);
  });
});
