import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const KEYS = [
  "works_statement_acceptance",
  "supplies_services_acceptance",
  "payment_refusal_notice",
  "payment_order",
  "payment_by_accountant",
  "final_settlement_submission",
  "final_settlement_review",
];

describe("execution milestone labels", () => {
  it.each(KEYS)("%s is defined in French and Arabic", (key) => {
    const frLabel = (fr.milestone as Record<string, string>)[key];
    const arLabel = (ar.milestone as Record<string, string>)[key];
    expect(frLabel?.trim()).toBeTruthy();
    expect(arLabel?.trim()).toBeTruthy();
    expect(arLabel).toMatch(/[؀-ۿ]/);
    expect(frLabel).not.toMatch(/[؀-ۿ]/);
  });

  it("names the article of each deadline in both languages", () => {
    for (const key of KEYS) {
      expect((fr.milestone as Record<string, string>)[key]).toMatch(/art\. 10[1-4]/);
      expect((ar.milestone as Record<string, string>)[key]).toMatch(/الفصل 10[1-4]/);
    }
  });
});
