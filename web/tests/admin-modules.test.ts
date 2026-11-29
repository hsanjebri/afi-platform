import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import {
  formatP95,
  parseLogLevel,
  parseModuleName,
  sortRows,
  statusTone,
  type ModuleAdminRow,
  type ModuleStatus,
} from "@/lib/admin-modules";

const row = (module: string, status: ModuleStatus, calls = 0): ModuleAdminRow => ({
  module, calls, errors: 0, p95_ms: null, window: 200, log_level: "INFO", status,
});

function keys(value: unknown, prefix = ""): string[] {
  return Object.entries(value as Record<string, unknown>).flatMap(([k, v]) =>
    typeof v === "object" && v !== null ? keys(v, `${prefix}${k}.`) : [`${prefix}${k}`],
  );
}

describe("sortRows", () => {
  it("puts failing first, then degraded, unknown, healthy, each by name", () => {
    const sorted = sortRows([
      row("b", "healthy", 3), row("a", "unknown"), row("z", "failing", 9), row("c", "degraded", 2), row("y", "failing", 7),
    ]);
    expect(sorted.map((r) => `${r.status}:${r.module}`)).toEqual([
      "failing:y", "failing:z", "degraded:c", "unknown:a", "healthy:b",
    ]);
  });

  it("keeps a module with no call in the list, as unknown and never healthy", () => {
    const sorted = sortRows([row("quiet", "unknown")]);
    expect(sorted).toHaveLength(1);
    expect(sorted[0].status).toBe("unknown");
    expect(statusTone("unknown")).not.toBe("safe");
  });
});

describe("formatP95", () => {
  it("shows an em dash when there is no p95", () => expect(formatP95(null)).toBe("—"));
  it("rounds to one decimal", () => {
    expect(formatP95(12.54)).toBe("12.5 ms");
    expect(formatP95(0)).toBe("0 ms");
  });
});

describe("statusTone", () => {
  it("makes a failing module critical so the badge stands out", () => {
    expect(statusTone("failing")).toBe("critical");
    expect(statusTone("degraded")).toBe("watch");
    expect(statusTone("healthy")).toBe("safe");
  });
});

describe("parsers", () => {
  it("accepts only the four levels, exactly", () => {
    for (const level of ["DEBUG", "INFO", "WARNING", "ERROR"]) expect(parseLogLevel(level)).toBe(level);
    for (const bad of ["CRITICAL", "debug", "", null, undefined, 3]) expect(parseLogLevel(bad)).toBeNull();
  });
  it("accepts only module-shaped names", () => {
    expect(parseModuleName("proc_or")).toBe("proc_or");
    for (const bad of ["../x", "Proc", "", "a b", null, "1a"]) expect(parseModuleName(bad)).toBeNull();
  });
});

describe("messages", () => {
  it("has the same adminModules keys in French and Arabic", () => {
    expect(keys(ar.adminModules).sort()).toEqual(keys(fr.adminModules).sort());
  });
  it("names every status, and states the API-process scope", () => {
    for (const cat of [fr, ar]) {
      expect(Object.keys(cat.adminModules.statuses).sort()).toEqual(["degraded", "failing", "healthy", "unknown"]);
      expect(cat.adminModules.scope.length).toBeGreaterThan(10);
    }
    expect(fr.adminModules.scope).toContain("processus API");
  });
});
