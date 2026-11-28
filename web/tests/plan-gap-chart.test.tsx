import { readFileSync } from "node:fs";
import { join } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";

import { datumTexts, rowCellsFromHtml } from "@/components/rassed/data-table";
import { PlanGapChart } from "@/components/rassed/plan-gap-chart";
import type { AppLocale } from "@/i18n/routing";
import { PLAN_GAP_STEPS, type PlanGapRow, type PlanGapStep, type PlanGaps } from "@/lib/rassed-dashboard";

const STEP_ROWS: PlanGapRow[] = [
  { n: 101, planned_month: "2026-03", actual_month: "2026-05", months_late: 2, reason: null },
  { n: 102, planned_month: "2026-04", actual_month: "2026-04", months_late: 0, reason: null },
  { n: 103, planned_month: "2026-06", actual_month: "2026-05", months_late: -1, reason: null },
  { n: 104, planned_month: null, actual_month: "2026-02", months_late: null, reason: "no_planned_month" },
  { n: 105, planned_month: "2026-09", actual_month: null, months_late: null, reason: "not_started" },
];

function step(key: PlanGapStep["step"], rows: PlanGapRow[]): PlanGapStep {
  const late = rows.filter((r) => (r.months_late ?? 0) > 0).length;
  const heading: PlanGapStep["heading"] =
    rows.length === 0
      ? { key: "planGap.empty", params: { step: key } }
      : late > 0
        ? { key: "planGap.late", params: { late, total: rows.length, step: key } }
        : { key: "planGap.noneLate", params: { total: rows.length, step: key } };
  return {
    step: key,
    source: "tracking",
    rows,
    missing_planned: rows.filter((r) => r.reason === "no_planned_month").length,
    missing_actual: 0,
    overdue_not_started: rows.filter((r) => r.reason === "not_started").length,
    heading,
  };
}

const planGaps: PlanGaps = {
  default_step: "launch",
  steps: [
    step("launch", STEP_ROWS),
    step("open_offers", []),
    step("purchasing_commission", []),
    step("send_to_markets_commission", []),
  ],
};

function render(locale: AppLocale, gaps: PlanGaps = planGaps, selected: PlanGapStep["step"] = "launch", current = {}) {
  const messages = JSON.parse(readFileSync(join(__dirname, "..", "messages", `${locale}.json`), "utf8"));
  const t = createTranslator({ locale, messages, namespace: "charts" });
  return renderToStaticMarkup(
    <PlanGapChart planGaps={gaps} step={selected} locale={locale} current={current} t={t} />,
  );
}

function barXs(html: string): Map<string, { x: number; width: number }> {
  const out = new Map<string, { x: number; width: number }>();
  for (const m of html.matchAll(/<rect\b([^>]*)>/g)) {
    const attrs = m[1];
    if (!/class="bar /.test(attrs)) continue;
    const row = /data-row="([^"]*)"/.exec(attrs)![1];
    out.set(row, { x: Number(/\sx="([^"]*)"/.exec(attrs)![1]), width: Number(/width="([^"]*)"/.exec(attrs)![1]) });
  }
  return out;
}

describe("PlanGapChart", () => {
  it("marks the selected step with aria-current and keeps the filters on the other links", () => {
    const html = render("fr", planGaps, "open_offers", { zone: "z1", start: "2026-01" });
    const links = [...html.matchAll(/<a\b([^>]*)>/g)].map((m) => m[1]);
    expect(links).toHaveLength(PLAN_GAP_STEPS.length);
    const current = links.filter((attrs) => attrs.includes("aria-current"));
    expect(current).toHaveLength(1);
    expect(current[0]).toContain("step=open_offers");
    const other = links.find((attrs) => attrs.includes("step=launch"))!;
    expect(other).not.toContain("aria-current");
    expect(other).toContain("zone=z1");
    expect(other).toContain("start=2026-01");
    expect(other).toContain('href="/fr/rassed?');
  });

  it("draws as many bars as rows without a reason", () => {
    const html = render("fr");
    expect(barXs(html).size).toBe(3);
    expect(html).toContain('data-testid="chart-plan-gap"');
    expect(html).toMatch(/<svg\b/);
  });

  it("test_reason_rows_listed_without_bar", () => {
    const html = render("fr");
    const bars = barXs(html);
    expect(bars.has("104")).toBe(false);
    expect(bars.has("105")).toBe(false);
    expect(datumTexts(html).map((d) => d.row)).not.toContain("104");
    const messages = JSON.parse(readFileSync(join(__dirname, "..", "messages", "fr.json"), "utf8"));
    const reasons = messages.charts.reasons;
    expect(rowCellsFromHtml(html, "104")[4]).toBe(reasons.no_planned_month);
    expect(rowCellsFromHtml(html, "105")[4]).toBe(reasons.not_started);
    const list = /data-testid="plan-gap-reasons">([\s\S]*?)<\/ul>/.exec(html)![1];
    expect(list).toContain(reasons.no_planned_month);
    expect(list).toContain(reasons.not_started);
  });

  it("test_every_drawn_number_is_in_the_table", () => {
    for (const locale of ["fr", "ar"] as const) {
      const html = render(locale);
      const data = datumTexts(html);
      expect(data).toHaveLength(3);
      for (const { row, text } of data) {
        expect(rowCellsFromHtml(html, row)).toContain(text);
      }
      expect(data.find((d) => d.row === "102")!.text).toBe("0");
    }
  });

  it("shows plus-N months for late rows and notes the missing and not-started counts", () => {
    const html = render("fr");
    expect(datumTexts(html).find((d) => d.row === "101")!.text).toBe("+2 mois");
    expect(html).toContain("1 ligne sans mois prévu");
    expect(html).toContain("1 étape prévue, pas encore commencée");
  });

  it("shows the never-reached count only when there are some", () => {
    const withActual = (count: number): PlanGaps => ({
      ...planGaps,
      steps: planGaps.steps.map((s) => (s.step === "launch" ? { ...s, missing_actual: count } : s)),
    });
    expect(render("fr")).not.toContain("jamais été atteinte");
    expect(render("fr", withActual(1))).toContain("1 ligne dont l’étape n’a jamais été atteinte");
    expect(render("fr", withActual(4))).toContain("4 lignes dont l’étape n’a jamais été atteinte");
    expect(render("ar", withActual(2))).toContain("سطران لم تبلغ مرحلتهما بعد");
    expect(render("ar")).not.toContain("لم تبلغ مرحلتها بعد");
  });

  it("mirrors late bars to the left in ar and to the right in fr", () => {
    const fr = barXs(render("fr"));
    const ar = barXs(render("ar"));
    const zero = (bars: Map<string, { x: number; width: number }>) => bars.get("102")!.x + bars.get("102")!.width / 2;
    // fr: the late bar starts at zero and extends right; the early bar lies left of zero
    expect(fr.get("101")!.x).toBeGreaterThanOrEqual(zero(fr) - 1);
    expect(fr.get("103")!.x + fr.get("103")!.width).toBeLessThanOrEqual(zero(fr) + 1);
    // ar: the late bar lies left of zero; the early bar to the right
    expect(ar.get("101")!.x + ar.get("101")!.width).toBeLessThanOrEqual(zero(ar) + 1);
    expect(ar.get("103")!.x).toBeGreaterThanOrEqual(zero(ar) - 1);
    expect(render("ar")).toContain('dir="rtl"');
  });

  it("shows the heading and no SVG for an empty step", () => {
    const html = render("fr", planGaps, "open_offers");
    expect(html).not.toMatch(/<svg\b/);
    expect(html).toContain("Aucune ligne pour l’étape « Ouverture des offres ».");
    const ar = render("ar", planGaps, "open_offers");
    expect(ar).not.toMatch(/<svg\b/);
  });
});
