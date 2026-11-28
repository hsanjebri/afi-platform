import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import {
  RISK_STEPS,
  RISK_THRESHOLDS,
  atRisk,
  blockingStep,
  riskPercent,
  riskTone,
  risksByLot,
  type LotRisk,
} from "@/lib/risk";

const lotRisk = (over: Partial<LotRisk> = {}): LotRisk => ({
  lot_id: "11.2",
  n: 11,
  status: "under_evaluation",
  j120: "2026-12-20",
  days_left: 23,
  risk: 0.4,
  simulated: true,
  label: "simulé",
  current_step: "evaluation_report",
  ...over,
});

describe("riskTone", () => {
  it("red from the high threshold, orange from the watch threshold, green below", () => {
    expect(riskTone(RISK_THRESHOLDS.high)).toBe("high");
    expect(riskTone(RISK_THRESHOLDS.high - 0.0001)).toBe("watch");
    expect(riskTone(RISK_THRESHOLDS.watch)).toBe("watch");
    expect(riskTone(RISK_THRESHOLDS.watch - 0.0001)).toBe("low");
    expect(riskTone(0)).toBe("low");
    expect(riskTone(1)).toBe("high");
  });

  it("no risk, no colour", () => {
    expect(riskTone(null)).toBe("none");
    expect(riskTone(undefined)).toBe("none");
    expect(riskTone(Number.NaN)).toBe("none");
  });

  it("keeps the thresholds in one place, high above watch", () => {
    expect(RISK_THRESHOLDS.high).toBe(0.5);
    expect(RISK_THRESHOLDS.watch).toBeLessThan(RISK_THRESHOLDS.high);
  });
});

describe("riskPercent, as proc_or's format_risk", () => {
  it.each([
    [null, true, "—"],
    [0, true, "< 1 %"],
    [0.0099, true, "< 1 %"],
    [0.01, true, "1 %"],
    [0.005, false, "1 %"],
    [0.125, true, "13 %"],
    [0.5, true, "50 %"],
    [0.99, true, "99 %"],
    [0.9901, true, "> 99 %"],
    [1, true, "> 99 %"],
    [1, false, "100 %"],
  ] as const)("%s (simulated: %s) reads %s", (risk, simulated, shown) => {
    expect(riskPercent(risk, simulated)).toBe(shown);
  });

  it("rounds half up, never to even", () => {
    expect(riskPercent(0.245, true)).toBe("25 %");
    expect(riskPercent(0.775, true)).toBe("78 %");
  });
});

describe("risk per lot", () => {
  it("indexes the risks by lot id", () => {
    const m = risksByLot([lotRisk(), lotRisk({ lot_id: "12", n: 12 })]);
    expect(m.get("11.2")?.n).toBe(11);
    expect(m.get("12")?.n).toBe(12);
    expect(m.get("13")).toBeUndefined();
  });

  it("names the step the lot waits for, nothing for an expired lot or an unknown step", () => {
    expect(blockingStep(lotRisk())).toBe("evaluation_report");
    expect(blockingStep(lotRisk({ current_step: null, risk: 1, simulated: false }))).toBeNull();
    expect(blockingStep(lotRisk({ current_step: "made_up" }))).toBeNull();
  });

  it("at risk follows the red chip", () => {
    expect(atRisk(lotRisk({ risk: 0.5 }))).toBe(true);
    expect(atRisk(lotRisk({ risk: 0.49 }))).toBe(false);
    expect(atRisk(lotRisk({ risk: null }))).toBe(false);
    expect(atRisk(undefined)).toBe(false);
  });
});

describe("risk messages", () => {
  it("every step proc_or can report has a French and an Arabic name", () => {
    for (const step of RISK_STEPS) {
      expect(fr.risk.step[step]).toBeTruthy();
      expect(ar.risk.step[step]).toBeTruthy();
    }
  });

  it("says when the risk is unavailable and labels simulated figures", () => {
    expect(fr.risk.unavailable).toBe("Risque indisponible");
    expect(fr.risk.simulated).toBe("simulé");
    expect(ar.risk.unavailable).toBeTruthy();
    expect(ar.risk.simulated).toBeTruthy();
  });
});
