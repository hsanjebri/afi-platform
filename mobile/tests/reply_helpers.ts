import type { Reply } from "../lib/dalila";

export const CONVERSATION_ID = "0123456789abcdef0123456789abcdef";
export const DEVICE_ID = "abcdefghijklmnop";

/** A valid ranked reply as the API writes it: Decimal scores are strings. */
export function rankedReply(overrides: Partial<Reply> = {}): Reply {
  return {
    conversation_id: CONVERSATION_ID,
    step: "ranked",
    text: "Voici trois lots.",
    tags: [{ kind: "LOT", ref: 7 }],
    choices: [{ key: "area:any", labels: { fr: "Peu importe", ar: "لا يهم" }, value: null }],
    ranked: [
      {
        rank: 1,
        lot_id: 7,
        zone_code: 12,
        zone_name_fr: "Zone A",
        zone_name_ar: "المنطقة أ",
        area: 5000,
        score: "0.40000",
        max_score: "1.0",
      },
    ],
    candidates: 3,
    outcome: "ranked",
    model_written: false,
    grounding_problems: [],
    simulated: true,
    ...overrides,
  };
}
