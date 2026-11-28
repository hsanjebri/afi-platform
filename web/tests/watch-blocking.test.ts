import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";

import type { AppLocale } from "@/i18n/routing";
import { intlLocale } from "@/lib/format";
import type { RiskAccess, RiskStatus } from "@/lib/rassed-dashboard";
import { BLOCKING_STEPS, blockingText } from "@/lib/watch-blocking";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const catalogues = { fr, ar } as const;

function translator(locale: AppLocale) {
  return createTranslator({
    locale: intlLocale(locale),
    messages: catalogues[locale] as never,
  }) as unknown as (key: string, values?: Record<string, number | string>) => string;
}

const FR: Record<string, string> = {
  tuneps_insertion: "Étape bloquante : insertion sur TUNEPS",
  opening: "Étape bloquante : ouverture des plis",
  sent_for_evaluation: "Étape bloquante : envoi en évaluation",
  evaluation_report: "Étape bloquante : rapport d’évaluation",
  commission_submission: "Étape bloquante : passage en commission",
  board_date: "Étape bloquante : séance du conseil d’administration",
  signature_date: "Étape bloquante : signature du contrat",
};
const AR: Record<string, string> = {
  tuneps_insertion: "المرحلة المعطلة : الإدراج في منظومة تونبس",
  opening: "المرحلة المعطلة : فتح الظروف",
  sent_for_evaluation: "المرحلة المعطلة : الإحالة على التقييم",
  evaluation_report: "المرحلة المعطلة : تقرير التقييم",
  commission_submission: "المرحلة المعطلة : العرض على اللجنة",
  board_date: "المرحلة المعطلة : جلسة مجلس الإدارة",
  signature_date: "المرحلة المعطلة : إمضاء العقد",
};
const EXPIRED = {
  fr: "Offres expirées, contrat non signé",
  ar: "انقضت صلاحية العروض دون إمضاء العقد",
} as const;

const STATUSES: RiskStatus[] = ["computed", "expired", "simulation_failed", "restricted"];

describe("blockingText", () => {
  it("maps each step code to its label in fr and ar", () => {
    for (const code of BLOCKING_STEPS) {
      const row = { risk_status: "computed" as RiskStatus, blocking_step: code };
      expect(blockingText(row, "full", translator("fr"))).toBe(FR[code]);
      expect(blockingText(row, "full", translator("ar"))).toBe(AR[code]);
    }
  });

  it("keeps the step codes in step with proc_contracts and the catalogues", () => {
    const source = readFileSync(resolve(__dirname, "../../platform/modules/proc_contracts/contract.py"), "utf-8");
    const literal = /^STEPS = \(([^)]*)\)/m.exec(source);
    expect(literal, "STEPS = (...) not found in contract.py").not.toBeNull();
    const steps = [...literal![1].matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);
    expect([...BLOCKING_STEPS]).toEqual(steps);
    for (const catalogue of [fr, ar]) {
      expect(Object.keys(catalogue.charts.watchlist.blocking.steps)).toEqual(steps);
    }
  });

  it("says offers expired for an expired row", () => {
    for (const locale of ["fr", "ar"] as const) {
      const row = { risk_status: "expired" as RiskStatus, blocking_step: null };
      expect(blockingText(row, "full", translator(locale))).toBe(EXPIRED[locale]);
    }
  });

  it("shows nothing to a restricted reader, whatever the row", () => {
    const access: RiskAccess = "restricted";
    for (const locale of ["fr", "ar"] as const) {
      for (const risk_status of STATUSES) {
        expect(blockingText({ risk_status, blocking_step: "board_date" }, access, translator(locale))).toBe("");
      }
    }
  });

  it("shows nothing on a restricted row even with full access", () => {
    expect(blockingText({ risk_status: "restricted", blocking_step: "board_date" }, "full", translator("fr"))).toBe("");
  });

  it("shows nothing without a step, with an unknown code, or when the simulation failed", () => {
    const t = translator("fr");
    expect(blockingText({ risk_status: "computed", blocking_step: null }, "full", t)).toBe("");
    const unknown = blockingText({ risk_status: "computed", blocking_step: "not_a_step" }, "full", t);
    expect(unknown).toBe("");
    expect(unknown).not.toContain("not_a_step");
    expect(blockingText({ risk_status: "simulation_failed", blocking_step: "opening" }, "full", t)).toBe("");
  });
});
