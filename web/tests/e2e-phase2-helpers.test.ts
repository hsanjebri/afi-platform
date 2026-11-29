import { describe, expect, it } from "vitest";
import { localiseDays } from "@/components/rassed/briefing-reply";
import { sourceText } from "@/lib/drafts";
import { extendedDue } from "@/lib/execution";
import { daysBetween, tunisToday } from "@/lib/tender-file";

describe("localiseDays", () => {
  it("shows API ISO days in French and Arabic", () => {
    expect(localiseDays("J120 le 2026-09-17", "fr")).toBe("J120 le 17 septembre 2026");
    expect(localiseDays("J120 le 2026-09-17", "ar")).not.toContain("2026-09-17");
  });
  it("leaves an impossible date and other numbers alone", () => {
    expect(localiseDays("réf 2026-02-30, 26 lots", "fr")).toBe("réf 2026-02-30, 26 lots");
  });
});

describe("sourceText", () => {
  it("translates the catalogue sources", () => {
    expect(sourceText("Tracking sheet: J120 = opening + 1 + 120 days", "fr")).toBe(
      "Fichier de suivi AFI : J120 = ouverture des plis + 1 + 120 jours",
    );
    expect(sourceText("Art. 53 (amended version)", "fr")).toBe("Article 53 (version modifiée)");
    expect(sourceText("Art. 101", "ar")).toBe("الفصل 101");
    expect(sourceText("غرامات التأخير.docx (AFI)", "fr")).toBe("غرامات التأخير.docx (AFI)");
  });
});

describe("extendedDue", () => {
  it("adds validated suspension days, as the analysis does (S-06: 20 + 5 = 25 Nov)", () => {
    expect(extendedDue("2026-11-20", 5)).toBe("2026-11-25");
    expect(extendedDue("2026-11-20", 0)).toBe("2026-11-20");
    expect(extendedDue("2026-11-20", undefined)).toBe("2026-11-20");
    expect(extendedDue("2026-12-30", 5)).toBe("2027-01-04");
  });
});

describe("tunisToday", () => {
  it("is the Tunis calendar day, one hour ahead of UTC", () => {
    expect(tunisToday(new Date("2026-11-28T23:30:00Z"))).toBe("2026-11-29");
    expect(tunisToday(new Date("2026-11-29T10:00:00Z"))).toBe("2026-11-29");
  });
  it("counts AO 1 as 73 days past its J120 of 17 September on 29 November", () => {
    expect(daysBetween("2026-11-29", "2026-09-17")).toBe(-73);
  });
});
