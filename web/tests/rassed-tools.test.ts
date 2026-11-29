import { describe, expect, it } from "vitest";
import {
  backtestDate,
  backtestRates,
  canEditLocation,
  canPrepareDraft,
  canReadOr,
  capShare,
  knownValues,
  legalQuery,
  locationError,
  newestFirst,
  parseLocationForm,
  penaltyQuery,
  prepareError,
  versionInForce,
} from "@/lib/rassed-tools";

const form = (fields: Record<string, string>) => ({ get: (k: string) => fields[k] ?? null });

describe("tender location (#51)", () => {
  it("only the procurement officer validates a location", () => {
    expect(canEditLocation(["procurement_officer"])).toBe(true);
    expect(canEditLocation(["director_general"])).toBe(false);
  });

  it("needs at least one place and is confirmed by a person", () => {
    expect(parseLocationForm(form({ zone: "  ", governorate: "", directorate: "" }))).toEqual({ ok: false, error: "empty" });
    expect(parseLocationForm(form({ governorate: "Sfax", note: "vu sur le plan" }))).toEqual({
      ok: true,
      body: { zone: null, governorate: "Sfax", directorate: null, confirmed: true, note: "vu sur le plan" },
    });
  });

  it("refuses an overlong value before the API does", () => {
    expect(parseLocationForm(form({ zone: "x".repeat(121) }))).toEqual({ ok: false, error: "tooLong" });
  });

  it("suggests the values already used, once each, sorted", () => {
    expect(knownValues([{ g: "Sfax" }, { g: "Bizerte" }, { g: "Sfax" }, { g: null }, { g: " " }], "g")).toEqual(["Bizerte", "Sfax"]);
  });

  it("lists decisions newest first", () => {
    const rows = [
      { id: 1, validated_at: "2026-10-01T10:00:00Z" },
      { id: 2, validated_at: "2026-11-01T10:00:00Z" },
    ];
    expect(newestFirst(rows).map((r) => r.id)).toEqual([2, 1]);
  });

  it.each([[422, "rejected"], [403, "forbidden"], [409, "readOnly"], [502, "unavailable"]] as const)("%i → %s", (s, k) => {
    expect(locationError(s)).toBe(k);
  });
});

describe("legal texts page query", () => {
  it("opens an article with the backend's own key format", () => {
    expect(legalQuery({ text: "decret-2014-1039", article: "72 bis", version: "2014-03-13" })).toEqual({
      mode: "article", textId: "decret-2014-1039", article: "72 bis", version: "2014-03-13",
    });
    expect(legalQuery({ text: "decret-2014-1039", article: "4.2" })).toMatchObject({ mode: "article", version: null });
  });

  it("searches, capped in length, with an optional text and all versions", () => {
    expect(legalQuery({ q: "délai de validité", text: "decret-2014-1039", all: "1" })).toEqual({
      mode: "search", q: "délai de validité", textId: "decret-2014-1039", allVersions: true,
    });
    expect(legalQuery({ q: "x".repeat(500) }).mode === "search" && (legalQuery({ q: "x".repeat(500) }) as { q: string }).q.length).toBe(300);
  });

  it.each([{}, { text: "Bad ID", article: "72" }, { text: "decret", article: "0" }, { article: "72" }])("falls back to browsing for %j", (p) => {
    expect(legalQuery(p).mode).toBe("browse");
  });

  it("picks the version in force today", () => {
    const text = {
      text_id: "d", rank: "decree",
      versions: [
        { version: "v1", effective_date: "2014-03-13", published: null, label: "", fictitious: false, languages: {} },
        { version: "v2", effective_date: "2025-01-01", published: null, label: "", fictitious: false, languages: {} },
        { version: "v3", effective_date: "2030-01-01", published: null, label: "", fictitious: false, languages: {} },
      ],
    };
    expect(versionInForce(text, "2026-11-29")?.version).toBe("v2");
    expect(versionInForce(text, "2010-01-01")).toBeNull();
  });
});

describe("late penalty calculator", () => {
  it("is empty until something is typed", () => {
    expect(penaltyQuery({ amount: "", rate: "", days: "", final: "" })).toBeNull();
  });

  it("builds the rule's query, with the contract's daily rate as written", () => {
    expect(penaltyQuery({ amount: "100 000,500", rate: "1/1000", days: "30", final: "" })).toEqual({
      ok: true, query: "amount_excl_vat=100000.500&daily_rate=1%2F1000&days_late=30",
    });
    expect(penaltyQuery({ amount: "100000", rate: "0,001", days: "30", final: "120000" })).toEqual({
      ok: true, query: "amount_excl_vat=100000&daily_rate=0.001&days_late=30&final_amount_excl_vat=120000",
    });
  });

  it.each([
    [{ amount: "abc", rate: "1/1000", days: "3", final: "" }, "amount"],
    [{ amount: "1000", rate: "1/0", days: "3", final: "" }, "rate"],
    [{ amount: "1000", rate: "un millième", days: "3", final: "" }, "rate"],
    [{ amount: "1000", rate: "1/1000", days: "-3", final: "" }, "days"],
    [{ amount: "1000", rate: "1/1000", days: "3", final: "x" }, "final"],
  ])("names the field to fix in %j", (input, error) => {
    expect(penaltyQuery(input)).toEqual({ ok: false, error });
  });

  it("shows how far the penalty goes toward the 5% cap", () => {
    expect(capShare({ uncapped: "3000.000", cap: "5000.000" })).toBe(60);
    expect(capShare({ uncapped: "30000.000", cap: "5000.000" })).toBe(100);
    expect(capShare({})).toBeNull();
  });
});

describe("portfolio rescue plan and backtest", () => {
  it("is read by the procurement officer, the secretariat and the DG", () => {
    expect(canReadOr(["committee_secretariat"])).toBe(true);
    expect(canReadOr(["finance", "technical"])).toBe(false);
  });

  it("defaults the backtest to 90 days ago and refuses a future date", () => {
    expect(backtestDate(undefined, "2026-11-29")).toBe("2026-08-31");
    expect(backtestDate("2026-12-31", "2026-11-29")).toBe("2026-08-31");
    expect(backtestDate("2026-06-01", "2026-11-29")).toBe("2026-06-01");
  });

  it("reads the confusion table as two plain rates", () => {
    expect(backtestRates({ warned_expired: 3, warned_on_time: 1, missed_expired: 1, quiet_on_time: 10 })).toEqual({
      precision: 0.75, recall: 0.75,
    });
    expect(backtestRates({})).toEqual({ precision: null, recall: null });
  });
});

describe("drafts prepared from an alert or a contract", () => {
  it("are prepared by the procurement officer, the secretariat and the DG", () => {
    expect(canPrepareDraft(["director_general"])).toBe(true);
    expect(canPrepareDraft(["evaluation_member"])).toBe(false);
  });
  it.each([[409, "notEligible"], [422, "missingData"], [404, "notFound"], [403, "forbidden"], [500, "unavailable"]] as const)("%i → %s", (s, k) => {
    expect(prepareError(s)).toBe(k);
  });
});

describe("formal notice eligibility", () => {
  it("follows proc_execution's FORMAL_NOTICE_STATUSES", async () => {
    const { formalNoticeEligible } = await import("@/lib/rassed-tools");
    expect(formalNoticeEligible("significant_delay")).toBe(true);
    expect(formalNoticeEligible("critical")).toBe(true);
    expect(formalNoticeEligible("on_track")).toBe(false);
    expect(formalNoticeEligible("delivered")).toBe(false);
  });
});
