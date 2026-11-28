import type { RiskAccess, WatchRow } from "@/lib/rassed-dashboard";

// Mirrors STEPS in platform/modules/proc_contracts/contract.py (a test pins the parity).
export const BLOCKING_STEPS = [
  "tuneps_insertion",
  "opening",
  "sent_for_evaluation",
  "evaluation_report",
  "commission_submission",
  "board_date",
  "signature_date",
] as const;

type Translator = (key: string, values?: Record<string, number | string>) => string;

function isKnownStep(code: string | null): code is (typeof BLOCKING_STEPS)[number] {
  return code !== null && (BLOCKING_STEPS as readonly string[]).includes(code);
}

// The line shown next to the risk: the blocking step, or the expired sentence.
// Empty for restricted readers, for rows without a computed risk and for an unknown code.
export function blockingText(
  row: Pick<WatchRow, "risk_status" | "blocking_step">,
  access: RiskAccess,
  t: Translator,
): string {
  if (access !== "full") return "";
  if (row.risk_status === "restricted") return "";
  if (row.risk_status === "expired") return t("charts.watchlist.blocking.expired");
  if (row.risk_status === "computed" && isKnownStep(row.blocking_step)) {
    return t("charts.watchlist.blocking.label", {
      step: t(`charts.watchlist.blocking.steps.${row.blocking_step}`),
    });
  }
  return "";
}
