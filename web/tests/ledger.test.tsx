import { readFileSync } from "node:fs";
import { join } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";

import { Ledger } from "@/components/rassed/ledger";
import type { AppLocale } from "@/i18n/routing";
import { formatNumber } from "@/lib/format";
import type { Summary } from "@/lib/rassed-dashboard";

const summary: Summary = {
  lots: 21,
  in_progress: 1234,
  under_evaluation: 7,
  alerts: 1500,
  urgent: 3,
  j120_expired: 2,
  missing_dates: 4,
  risk_not_computed: null,
};

function render(locale: AppLocale, value: Summary) {
  const messages = JSON.parse(readFileSync(join(__dirname, "..", "messages", `${locale}.json`), "utf8"));
  const t = createTranslator({ locale, messages, namespace: "charts" });
  const tDashboard = createTranslator({ locale, messages, namespace: "dashboard" });
  return {
    html: renderToStaticMarkup(<Ledger summary={value} locale={locale} t={t} tDashboard={tDashboard} />),
    tDashboard,
  };
}

describe("Ledger", () => {
  it.each(["fr", "ar"] as const)("test_ledger_renders_final_server_values (%s)", (locale) => {
    const { html, tDashboard } = render(locale, summary);
    for (const value of [summary.in_progress, summary.under_evaluation, summary.alerts, summary.j120_expired]) {
      expect(html).toContain(`>${formatNumber(value, locale)}</span>`);
    }
    expect(html).toContain(tDashboard("inProgress"));
    expect(html).toContain(tDashboard("urgent", { count: 3 }));
    expect(html).toContain('data-testid="ledger-missing-dates"');
    expect(html).toContain("ledger-cell-watched");
    expect(html).toContain("watch-frame");
  });

  it("ledger-total contains 21 for lots == 21", () => {
    const { html } = render("fr", summary);
    const total = /data-testid="ledger-total">([^<]*)</.exec(html);
    expect(total?.[1]).toContain("21");
  });

  it("omits the missing-dates line and the watch frame when nothing is flagged", () => {
    const { html } = render("fr", { ...summary, missing_dates: 0, j120_expired: 0, urgent: 0 });
    expect(html).not.toContain("ledger-missing-dates");
    expect(html).not.toContain("watch-frame");
  });

  it("has no use client and no Counter import", () => {
    const source = readFileSync(join(__dirname, "..", "components", "rassed", "ledger.tsx"), "utf8");
    expect(source).not.toMatch(/use client/);
    expect(source).not.toMatch(/Counter/);
  });
});
