import { describe, expect, it } from "vitest";
import { config } from "@/proxy";
import { routing } from "@/i18n/routing";
import { AREAS } from "@/lib/access";

describe("proxy matcher", () => {
  const patterns = config.matcher.join(" ");

  it("covers the root, every locale and every area", () => {
    expect(config.matcher).toContain("/");
    for (const locale of routing.locales) expect(patterns).toContain(locale);
    for (const area of AREAS) expect(patterns).toContain(area);
  });
});
