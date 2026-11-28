import { readdirSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const page = readFileSync(new URL("../app/[locale]/(rassed)/rassed/page.tsx", import.meta.url), "utf8");

describe("rassed dashboard page", () => {
  it("test_page_imports_no_figure_helper_and_no_counter", () => {
    expect(page).toContain("/dashboard/rassed");
    expect(page).not.toContain("/tenders");
    expect(page).not.toContain("/alerts");
    for (const name of ["summarize", "statusCounts", "pipeline", "watchlist(", "deadlineGauge"]) {
      expect(page).not.toMatch(new RegExp(`import[^;]*\\b${name.replace("(", "")}\\b[^;]*from "@/lib/dashboard"`));
    }
    expect(page).not.toContain("@/lib/dashboard");
    expect(page).not.toContain("@/components/counter");
  });

  it("test_no_dashboard_component_is_a_client_component", () => {
    const dir = new URL("../components/rassed/", import.meta.url);
    const files = readdirSync(dir).filter((f) => f.endsWith(".tsx"));
    expect(files.length).toBeGreaterThan(0);
    for (const file of files) {
      expect(readFileSync(new URL(file, dir), "utf8"), file).not.toMatch(/["']use client["']/);
    }
  });

  it("carries the dashboard marker once and streams nothing", () => {
    expect(page.split('data-testid="rassed-dashboard"').length - 1).toBe(1);
    expect(page).not.toMatch(/Suspense/);
    const dir = new URL("../components/rassed/", import.meta.url);
    for (const file of readdirSync(dir).filter((f) => f.endsWith(".tsx"))) {
      expect(readFileSync(new URL(file, dir), "utf8"), file).not.toContain('"rassed-dashboard"');
    }
  });
});
