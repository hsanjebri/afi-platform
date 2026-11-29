import { describe, expect, it } from "vitest";
import { safeNext, splitLocale } from "@/lib/paths";
import { signInRedirect } from "@/lib/gate";
import { landingPath } from "@/lib/landing";

describe("splitLocale", () => {
  it("separates a known locale", () => {
    expect(splitLocale("/ar/rassed/x")).toEqual({ locale: "ar", rest: "/rassed/x" });
    expect(splitLocale("/fr")).toEqual({ locale: "fr", rest: "/" });
    expect(splitLocale("/en/rassed/x")).toEqual({ locale: "en", rest: "/rassed/x" });
  });
  it("leaves an unknown or missing locale", () => {
    expect(splitLocale("/xx/rassed")).toEqual({ locale: null, rest: "/xx/rassed" });
    expect(splitLocale("/rassed")).toEqual({ locale: null, rest: "/rassed" });
  });
});

describe("safeNext", () => {
  it.each(["/fr/rassed", "/ar/admin", "/fr/rassed/tenders/3?tab=risk"])("keeps %s", (v) =>
    expect(safeNext(v)).toBe(v),
  );

  it.each([
    null,
    undefined,
    "",
    "rassed",
    "https://evil.example/fr/rassed",
    "//evil.example/fr/rassed",
    "/\\evil.example/fr/rassed",
    "/fr\\rassed",
    "javascript:alert(1)",
    "/fr/sign-in",
    "/fr",
    "/rassed",
    "/xx/rassed",
    "/fr/rassed\n",
    "/fr/rassed\u0000",
  ])("refuses %j", (v) => expect(safeNext(v)).toBeNull());

  it("refuses a value over 512 characters and keeps one of exactly 512", () => {
    const base = "/fr/rassed/";
    expect(safeNext(base + "a".repeat(512 - base.length))).not.toBeNull();
    expect(safeNext(base + "a".repeat(513 - base.length))).toBeNull();
  });

  it("drops a fragment and normalises dot segments without leaving the area check", () => {
    expect(safeNext("/fr/rassed#x")).toBe("/fr/rassed");
    expect(safeNext("/fr/rassed/../sign-in")).toBeNull();
  });
});

describe("signInRedirect (proxy)", () => {
  it("lets any request through with a session cookie", () => {
    expect(signInRedirect("/fr/rassed", "", true)).toBeNull();
  });

  it("sends a console page without a session to sign-in, keeping the target", () => {
    expect(signInRedirect("/ar/rassed/x", "?a=1", false)).toBe("/ar/sign-in?next=%2Far%2Frassed%2Fx%3Fa%3D1");
  });

  it("uses the default locale when the path has none", () => {
    expect(signInRedirect("/admin", "", false)).toBe("/fr/sign-in?next=%2Ffr%2Fadmin");
  });

  it.each(["/fr/sign-in", "/fr", "/", "/ar"])("leaves %s to the pages", (p) =>
    expect(signInRedirect(p, "", false)).toBeNull(),
  );

  it("the target it keeps passes safeNext", () => {
    const to = signInRedirect("/fr/dalila", "", false)!;
    expect(safeNext(new URL(to, "http://x").searchParams.get("next"))).toBe("/fr/dalila");
  });
});

describe("landingPath", () => {
  it("goes to the requested page when the user may open its area", () => {
    expect(landingPath("fr", ["director_general"], "/fr/rassed/tenders/3")).toBe("/fr/rassed/tenders/3");
  });

  it("goes home when the user may not open the requested area", () => {
    expect(landingPath("fr", ["super_admin"], "/fr/rassed")).toBe("/fr/admin");
    expect(landingPath("ar", ["dalila_admin"], "/ar/admin")).toBe("/ar/dalila");
  });

  it("goes home when the requested page is unsafe or missing", () => {
    expect(landingPath("ar", ["finance"], "//evil.example")).toBe("/ar/rassed");
    expect(landingPath("fr", ["finance"], null)).toBe("/fr/rassed");
    expect(landingPath("fr", ["finance"], 42)).toBe("/fr/rassed");
  });

  it("goes to the locale root when the user has no area", () => {
    expect(landingPath("fr", [], "/fr/rassed")).toBe("/fr");
  });
});
