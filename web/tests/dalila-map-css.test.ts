import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { STATE_STYLES } from "@/lib/dalila-map-style";
import { STYLE_CLASSES } from "@/lib/dalila-map-types";

const css = readFileSync(resolve(__dirname, "../components/dalila/dalila-map.css"), "utf8");

/** The text of every rule whose selector mentions the given fragment. */
function rulesFor(fragment: string): string[] {
  const out: string[] = [];
  const re = /([^{}]+)\{([^{}]*)\}/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(css))) if (m[1].includes(fragment)) out.push(m[2]);
  return out;
}

describe("dalila-map.css", () => {
  it("test_every_style_class_has_a_swatch_rule", () => {
    for (const cls of STYLE_CLASSES) {
      const bodies = rulesFor(`[data-style="${cls}"]`);
      expect(bodies.length, cls).toBeGreaterThan(0);
      expect(bodies.join("\n").toLowerCase(), cls).toContain(STATE_STYLES[cls].colour.toLowerCase());
    }
  });

  it("test_no_physical_direction_properties", () => {
    const banned = [
      /(^|[\s;{])left\s*:/,
      /(^|[\s;{])right\s*:/,
      /margin-left\s*:/,
      /margin-right\s*:/,
      /padding-left\s*:/,
      /padding-right\s*:/,
      /text-align\s*:\s*(left|right)/,
    ];
    for (const re of banned) expect(css, String(re)).not.toMatch(re);
  });

  it("test_single_column_breakpoint_exists", () => {
    const media = /@media[^{]*(max-width:\s*959(\.98)?px|max-width:\s*960px|width\s*<\s*960px)[^{]*\{([\s\S]*?\n\})/.exec(css);
    expect(media).not.toBeNull();
    expect(media![0]).toMatch(/\.dalila-workspace\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)\s*;/);
    expect(media![0]).toMatch(/min-block-size:\s*320px/);
  });

  it("test_collapsed_table_has_no_overflow_only_its_wrapper_scrolls", () => {
    const details = rulesFor(".dalila-map-data {").join("\n") + rulesFor(".dalila-map-data{").join("\n");
    const own = css.match(/\.dalila-map-data\s*\{([^{}]*)\}/)?.[1] ?? "";
    expect(own).not.toBe("");
    expect(own).not.toMatch(/overflow/);
    expect(details).not.toMatch(/overflow/);
    const wrapper = css.match(/\.dalila-map-data-scroll\s*\{([^{}]*)\}/)?.[1] ?? "";
    expect(wrapper).toMatch(/overflow-x:\s*auto/);
  });
});

const conversationCss = readFileSync(resolve(__dirname, "../components/dalila/dalila-conversation.css"), "utf8");

describe("dalila-conversation.css", () => {
  it("test_conversation_form_overrides_the_legal_assistant_grid", () => {
    const re = /([^{}]+)\{([^{}]*)\}/g;
    const bodies: string[] = [];
    let m: RegExpExecArray | null;
    while ((m = re.exec(conversationCss))) {
      if (m[1].includes(".workspace .assistant.dalila-conversation > form")) bodies.push(m[2]);
    }
    const all = bodies.join("\n");
    expect(bodies.length).toBeGreaterThan(0);
    expect(all).toMatch(/display:\s*flex/);
    expect(all).not.toMatch(/display:\s*grid/);
    expect(all).toMatch(/grid-column:\s*auto/);
    expect(all).toMatch(/grid-row:\s*auto/);
  });
});

describe("dalila-conversation.css choice buttons", () => {
  it("test_choice_buttons_wrap_with_a_gap", () => {
    const re = /([^{}]+)\{([^{}]*)\}/g;
    const bodies: string[] = [];
    let m: RegExpExecArray | null;
    while ((m = re.exec(conversationCss))) {
      if (/\.dalila-conversation\s+\.choice-buttons\s*$/.test(m[1].trim())) bodies.push(m[2]);
    }
    const all = bodies.join("\n");
    expect(bodies.length).toBeGreaterThan(0);
    expect(all).toMatch(/display:\s*flex/);
    expect(all).toMatch(/flex-wrap:\s*wrap/);
    expect(all).toMatch(/gap:\s*0\.5rem/);
  });
});

describe("dalila-map.css zone list", () => {
  it("test_zone_list_has_no_bullets_and_a_pressed_rule", () => {
    const list = rulesFor(".dalila-map-zones ul").join("\n");
    expect(list).toMatch(/list-style:\s*none/);
    expect(css).toMatch(/\.dalila-map-zones[^{]*\[aria-pressed="true"\]/);
    expect(css).toMatch(/\.dalila-map-zones[^{]*:focus-visible/);
  });
});
