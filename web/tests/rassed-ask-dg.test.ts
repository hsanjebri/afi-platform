import { describe, expect, it } from "vitest";

import { showsAskData } from "@/lib/rassed-ask";

describe("Interroger les données on the dashboard", () => {
  it("test_hidden_for_the_director_general_even_with_another_role", () => {
    expect(showsAskData(["director_general"])).toBe(false);
    expect(showsAskData(["director_general", "super_admin"])).toBe(false);
  });

  it("test_kept_for_the_other_roles_and_for_no_session", () => {
    expect(showsAskData(["procurement_officer"])).toBe(true);
    expect(showsAskData(["super_admin"])).toBe(true);
    expect(showsAskData([])).toBe(true);
  });
});
