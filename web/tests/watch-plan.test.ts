import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import {
  canDecidePlan,
  filterMatches,
  monthLabel,
  parsePlanDecision,
  parsePlanFilter,
  planCounts,
  planError,
  worstDelay,
  type PlanMatch,
  type PlanMatchReport,
} from "@/lib/plan";
import {
  canDecideWatch,
  canReadWatch,
  isWatchListing,
  parseWatchDecision,
  parseWatchFilter,
  safeLink,
  watchError,
  watchPath,
} from "@/lib/watch";

const form = (v: Record<string, string>) => ({ get: (k: string) => v[k] ?? null });

const match = (over: Partial<PlanMatch>): PlanMatch => ({
  n: 1,
  plan_n: 1,
  status: "proposed",
  decided_by_person: false,
  score: 0.8,
  reason: null,
  kind: "works",
  zone: null,
  steps: [],
  ...over,
});

describe("regulatory watch", () => {
  it("follows the module's reader and validator roles", () => {
    expect(canReadWatch(["director_general"])).toBe(true);
    expect(canReadWatch(["technical"])).toBe(false);
    expect(canDecideWatch(["legal_admin"])).toBe(true);
    expect(canDecideWatch(["director_general", "procurement_officer"])).toBe(false);
  });

  it("reads the filter and asks the API for it", () => {
    expect(parseWatchFilter(undefined)).toBe("pending");
    expect(parseWatchFilter("accepted")).toBe("accepted");
    expect(parseWatchFilter(["rejected"])).toBe("rejected");
    expect(parseWatchFilter("applied")).toBe("pending");
    expect(watchPath("all")).toBe("/watch/items?limit=200");
    expect(watchPath("pending")).toBe("/watch/items?status=pending&limit=200");
  });

  it("only links https sources from the scraped page", () => {
    expect(safeLink("https://www.example.tn/avis/12")).toBe("https://www.example.tn/avis/12");
    expect(safeLink("http://www.example.tn/avis/12")).toBeNull();
    expect(safeLink("javascript:alert(1)")).toBeNull();
    expect(safeLink("not a url")).toBeNull();
  });

  it("checks a decision before sending and names refusals", () => {
    expect(parseWatchDecision(form({ id: "4", decision: "accepted", note: " vu " }))).toEqual({
      ok: true,
      value: { id: 4, decision: "accepted", note: "vu" },
    });
    expect(parseWatchDecision(form({ id: "4", decision: "applied" }))).toEqual({ ok: false, error: "invalid" });
    expect(parseWatchDecision(form({ id: "-1", decision: "rejected" }))).toEqual({ ok: false, error: "invalid" });
    expect(parseWatchDecision(form({ id: "4", decision: "rejected", note: "x".repeat(2001) }))).toEqual({ ok: false, error: "tooLong" });
    expect(watchError(409)).toBe("conflict");
    expect(watchError(503)).toBe("notAudited");
    expect(isWatchListing({ digest: null, items: [] })).toBe(true);
    expect(isWatchListing({ items: "x" })).toBe(false);
  });
});

describe("annual plan matching", () => {
  const report: PlanMatchReport = {
    tenders: [
      match({ n: 1, steps: [{ step: "publish", tracked_step: "tuneps_insertion", planned: "2026-03", actual: "2026-04", months_late: 1 }] }),
      match({ n: 2, status: "confirmed", decided_by_person: true }),
      match({ n: 3, status: "unmatched", plan_n: null, reason: "plan_line_taken", score: null }),
    ],
    unmatched_plan_lines: [{ plan_n: 21, object: "x", kind: "study", zone: null }],
    consultations_excluded: 5,
    to_decide: 2,
  };

  it("counts and filters what a person still has to decide", () => {
    expect(planCounts(report)).toEqual({ tracked: 3, confirmed: 1, proposed: 1, unmatched: 1, toDecide: 2, lateSteps: 1 });
    expect(filterMatches(report.tenders, "to_decide").map((m) => m.n)).toEqual([1, 3]);
    expect(filterMatches(report.tenders, "confirmed").map((m) => m.n)).toEqual([2]);
    expect(filterMatches(report.tenders, "all")).toHaveLength(3);
    expect(parsePlanFilter("confirmed")).toBe("confirmed");
    expect(parsePlanFilter("x")).toBe("to_decide");
  });

  it("reads the worst delay and the months", () => {
    expect(worstDelay(report.tenders[0])).toBe(1);
    expect(worstDelay(report.tenders[1])).toBeNull();
    expect(monthLabel(null, "fr")).toBe("—");
    expect(monthLabel("2026-13x", "fr")).toBe("—");
    expect(monthLabel("2026-04", "fr")).toMatch(/2026/);
  });

  it("checks the decision: a line number, or none", () => {
    expect(parsePlanDecision(form({ n: "3", plan_n: "21", note: "" }))).toEqual({ ok: true, value: { n: 3, plan_n: 21, note: null } });
    expect(parsePlanDecision(form({ n: "3", plan_n: "none" }))).toEqual({ ok: true, value: { n: 3, plan_n: null, note: null } });
    expect(parsePlanDecision(form({ n: "3", plan_n: "" }))).toEqual({ ok: false, error: "invalid" });
    expect(parsePlanDecision(form({ n: "3", plan_n: "1.5" }))).toEqual({ ok: false, error: "invalid" });
    expect(parsePlanDecision(form({ n: "x", plan_n: "2" }))).toEqual({ ok: false, error: "invalid" });
    expect(planError(422)).toBe("rejected");
    expect(planError(409)).toBe("readOnly");
    expect(canDecidePlan(["procurement_officer"])).toBe(true);
    expect(canDecidePlan(["director_general"])).toBe(false);
  });

  it("sends confirmed only from the confirmation step", () => {
    const actions = readFileSync("app/[locale]/(rassed)/rassed/plan/actions.ts", "utf8");
    expect(actions).toContain("confirmed: true");
    const formSrc = readFileSync("app/[locale]/(rassed)/rassed/plan/decide-form.tsx", "utf8");
    expect(formSrc.indexOf('type="submit"')).toBeGreaterThan(formSrc.indexOf("choice === null"));
  });
});

describe("messages and navigation", () => {
  it("has the watch and plan screens in both languages, keys aligned", () => {
    for (const ns of ["watch", "plan"] as const) {
      expect(Object.keys(ar[ns]).sort()).toEqual(Object.keys(fr[ns]).sort());
      expect(Object.keys(ar[ns].errors).sort()).toEqual(Object.keys(fr[ns].errors).sort());
    }
    expect(Object.keys(ar.plan.stepName).sort()).toEqual(Object.keys(fr.plan.stepName).sort());
  });

  it("lists preparation, plan and watch in the sidebar with labels", () => {
    const nav = readFileSync("components/rassed-tabs.tsx", "utf8");
    for (const href of ["/rassed/preparation", "/rassed/plan", "/rassed/veille"]) expect(nav).toContain(href);
    for (const key of ["preparation", "plan", "watch"] as const) {
      expect(fr.rassedNav[key]).toBeTruthy();
      expect(ar.rassedNav[key]).toBeTruthy();
    }
  });
});
