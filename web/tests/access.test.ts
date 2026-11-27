import { describe, expect, it } from "vitest";
import { AREAS, areaOf, canOpen, homeArea, openAreas } from "@/lib/access";
import { ROLES } from "@/lib/roles";

describe("area access", () => {
  it("every role opens at least one area, so nobody lands on an empty console", () => {
    for (const role of ROLES) expect(openAreas([role]).length, role).toBeGreaterThan(0);
  });

  it("the super admin opens administration only and no business area", () => {
    expect(openAreas(["super_admin"])).toEqual(["admin"]);
    expect(canOpen("rassed", ["super_admin"])).toBe(false);
    expect(canOpen("dalila", ["super_admin"])).toBe(false);
  });

  it("business roles never open administration", () => {
    for (const role of ROLES.filter((r) => r !== "super_admin")) expect(canOpen("admin", [role]), role).toBe(false);
  });

  it("the director general and the procurement officer open Rassed", () => {
    expect(canOpen("rassed", ["director_general"])).toBe(true);
    expect(canOpen("rassed", ["procurement_officer"])).toBe(true);
    expect(canOpen("dalila", ["director_general"])).toBe(false);
  });

  it("Dalila roles open Dalila and not Rassed", () => {
    expect(openAreas(["dalila_admin"])).toEqual(["dalila"]);
    expect(openAreas(["afi_agent"])).toEqual(["dalila"]);
  });

  it("no role opens nothing and has no home", () => {
    for (const area of AREAS) expect(canOpen(area, [])).toBe(false);
    expect(homeArea([])).toBeNull();
  });

  it("several roles open the union, in console order, and home is the first", () => {
    expect(openAreas(["afi_agent", "finance"])).toEqual(["rassed", "dalila"]);
    expect(homeArea(["afi_agent", "finance"])).toBe("rassed");
  });
});

describe("areaOf", () => {
  it.each([
    ["/rassed", "rassed"],
    ["/rassed/", "rassed"],
    ["/rassed/tenders/12", "rassed"],
    ["/dalila", "dalila"],
    ["/admin", "admin"],
  ])("%s belongs to %s", (path, area) => expect(areaOf(path)).toBe(area));

  it.each(["/", "", "/sign-in", "/rassedx", "/Rassed", "rassed", "/x/rassed"])("%j is no area", (path) =>
    expect(areaOf(path)).toBeNull(),
  );
});
