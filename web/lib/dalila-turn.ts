/**
 * The conversation's state between turns. It lives outside the "use server" actions file on purpose: a
 * "use server" module may only export async functions, and a constant exported from it reaches the browser as a
 * server reference, not as this object (state.error was then undefined and the page crashed).
 */
import type { Reply } from "@/lib/dalila-conversation";

export type TurnState = {
  /** The reply the API gave, or null before the first turn and after a forget. */
  reply: Reply | null;
  /** A failure the screen tells apart: a refused body or an unreachable API. */
  error: "invalid" | "unavailable" | null;
  /** The text the visitor typed, kept so a refusal does not empty the field. */
  text: string;
};

export const INITIAL_TURN: TurnState = { reply: null, error: null, text: "" };
