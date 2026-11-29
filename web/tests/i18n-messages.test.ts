import { describe, expect, it } from "vitest";
import { mergeMessages } from "@/i18n/messages";

describe("mergeMessages", () => {
  it("test_merge_overrides_leaf", () => {
    expect(mergeMessages({ a: "fr", b: "fr" }, { a: "en" })).toEqual({ a: "en", b: "fr" });
  });

  it("test_merge_keeps_missing_from_base", () => {
    expect(mergeMessages({ a: "fr", b: "fr" }, {})).toEqual({ a: "fr", b: "fr" });
    expect(mergeMessages({ a: "fr" }, { c: "en" })).toEqual({ a: "fr", c: "en" });
  });

  it("test_merge_is_deep", () => {
    const base = { x: { y: { z: "fr", w: "fr" }, v: "fr" } };
    const own = { x: { y: { z: "en" } } };
    expect(mergeMessages(base, own)).toEqual({ x: { y: { z: "en", w: "fr" }, v: "fr" } });
  });

  it("test_merge_does_not_mutate_inputs", () => {
    const base = { x: { y: "fr", k: "fr" } };
    const own = { x: { y: "en" }, n: { m: "en" } };
    const result = mergeMessages(base, own);
    expect(base).toEqual({ x: { y: "fr", k: "fr" } });
    expect(own).toEqual({ x: { y: "en" }, n: { m: "en" } });
    (result.x as Record<string, string>).y = "changed";
    (result.n as Record<string, string>).m = "changed";
    expect(base.x.y).toBe("fr");
    expect(own.x.y).toBe("en");
    expect(own.n.m).toBe("en");
  });

  it("test_merge_type_clash_keeps_base", () => {
    expect(mergeMessages({ a: { b: "fr" }, c: "fr" }, { a: "en", c: { d: "en" } })).toEqual({
      a: { b: "fr" },
      c: "fr",
    });
  });
});
