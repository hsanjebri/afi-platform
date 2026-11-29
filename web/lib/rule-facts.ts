/**
 * Rule values shown on the home and sign-in pages. They are copies, kept honest by
 * tests/rule-facts.test.ts, which reads them back from their sources:
 * data/rassed/rules/rules_draft.yaml (offer_validity_j120 and its milestones, evaluation_target)
 * and platform/modules/proc_rules/service.py (PENALTY_CAP).
 */
export const RULE_FACTS: ReadonlyArray<{ key: string; value: number | null; unit: string }> = [
  { key: "j120", value: 121, unit: "days" },
  // AFI's internal evaluation target is not a fact until a person validates it (#62): no number is shown for it here.
  { key: "evaluation", value: null, unit: "days" },
  { key: "penaltyCap", value: 5, unit: "percent" },
];

/** The facts that have a value to show: an internal rule awaiting validation has none. */
export const SHOWN_FACTS = RULE_FACTS.filter((f): f is typeof f & { value: number } => f.value !== null);

/** Offer-validity milestones, in days after bid opening (offer_validity_j120 milestones and days). */
export const OFFER_MILESTONES = [
  { key: "j60", day: 61 },
  { key: "j120_minus_45", day: 76 },
  { key: "j90", day: 91 },
  { key: "j120", day: 121 },
] as const;
