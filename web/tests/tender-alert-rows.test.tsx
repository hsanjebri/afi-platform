import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const page = readFileSync(new URL("../app/[locale]/(rassed)/rassed/ao/[n]/page.tsx", import.meta.url), "utf8");
const alertsPage = readFileSync(new URL("../app/[locale]/(rassed)/rassed/alerts/page.tsx", import.meta.url), "utf8");

const marker = '{a.rule_status === "to_confirm" && <span className="entry-flag">{t("alerts.toConfirm")}</span>}';

describe("tender page alert rows", () => {
  it("shows the to-confirm marker only for to_confirm alerts, like the alerts page", () => {
    expect(page).toContain(marker);
    expect(alertsPage).toContain(marker);
    expect(page.split('t("alerts.toConfirm")').length - 1).toBe(1);
  });

  it("keys a row by lot, milestone and trigger entry so same-milestone execution alerts stay distinct", () => {
    expect(page).toContain("key={`${a.lot_id}-${a.milestone}-${a.trigger_entry ?? \"\"}`}");
    const key = (a: { lot_id: string; milestone: string; trigger_entry?: number | null }) =>
      `${a.lot_id}-${a.milestone}-${a.trigger_entry ?? ""}`;
    const one = { lot_id: "11.2", milestone: "m", trigger_entry: 1 };
    const two = { lot_id: "11.2", milestone: "m", trigger_entry: 2 };
    expect(new Set([key(one), key(two)]).size).toBe(2);
  });

  it("has the marker text in both catalogues", () => {
    expect(fr.alerts.toConfirm).toBe("à confirmer");
    expect(ar.alerts.toConfirm.length).toBeGreaterThan(0);
  });
});
