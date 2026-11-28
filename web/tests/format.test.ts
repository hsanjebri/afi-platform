import { describe, expect, it } from "vitest";
import { formatDate, formatMonth, formatNumber, formatPercent, intlLocale } from "@/lib/format";

describe("format", () => {
  it("maps app locales to Intl locales", () => {
    expect(intlLocale("ar")).toBe("ar-TN");
    expect(intlLocale("fr")).toBe("fr-TN");
  });

  it("formats a date in French and Arabic", () => {
    expect(formatDate("2026-03-01", "fr")).toContain("2026");
    expect(formatDate("2026-03-01", "fr")).toMatch(/^1 /);
    expect(formatDate("2026-03-01", "ar")).toContain("2026");
    expect(formatDate("2026-03-01", "ar")).toMatch(/^01\D+03\D+2026$/);
    expect(formatDate("2026-03-01", "ar")).not.toBe(formatDate("2026-03-01", "fr"));
  });

  it("keeps 2026-03-01 on 1 March whatever the process time zone", () => {
    const saved = process.env.TZ;
    try {
      for (const tz of ["America/Los_Angeles", "Pacific/Kiritimati", "UTC"]) {
        process.env.TZ = tz;
        expect(formatDate("2026-03-01", "fr")).toMatch(/^1 /);
        expect(formatMonth("2026-03", "fr")).toContain("mars");
      }
    } finally {
      if (saved === undefined) delete process.env.TZ;
      else process.env.TZ = saved;
    }
  });

  it("formats a month", () => {
    expect(formatMonth("2026-06", "fr")).toBe("juin 2026");
    expect(formatMonth("2026-06", "ar")).toContain("2026");
  });

  it("formats numbers and percentages", () => {
    expect(formatNumber(1234, "fr")).not.toBe("1234");
    expect(formatPercent(0.5, "fr")).toContain("50");
    expect(formatPercent(0.4959, "fr")).toContain("49,6");
  });

  it("test_arabic_digits_are_western", () => {
    expect(new Intl.NumberFormat("ar-TN").resolvedOptions().numberingSystem).toBe("latn");
    expect(formatNumber(21, "ar")).toBe("21");
    expect(formatNumber(3, "ar")).toBe("3");
    expect(formatDate("2026-03-01", "ar")).toMatch(/[0-9]/);
    expect(formatDate("2026-03-01", "ar")).not.toMatch(/[٠-٩]/);
    expect(formatNumber(21, "ar")).not.toMatch(/[٠-٩]/);
  });
});
