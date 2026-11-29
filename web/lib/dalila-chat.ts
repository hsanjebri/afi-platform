/**
 * The chat transcript of the Dalila screen. The API keeps the conversation and answers one turn at a time; the
 * screen keeps what was said on this page (your choice or words, then Dalila's reply) so it reads as a chat.
 * Nothing here computes a fact: replies are kept exactly as the API wrote them.
 */
import type { DalilaMood } from "@/components/dalila/dalila-mascot";
import type { Reply } from "@/lib/dalila-conversation";

export type ChatError = "invalid" | "unavailable";

export type ChatEntry =
  | { id: number; who: "you"; text: string; spoken: boolean }
  | { id: number; who: "dalila"; reply: Reply }
  | { id: number; who: "error"; error: ChatError };

/** The longest transcript kept on screen: older turns drop off the top, the API still holds the conversation. */
export const THREAD_MAX = 60;

function nextId(thread: ChatEntry[]): number {
  return (thread.at(-1)?.id ?? 0) + 1;
}

function bounded(thread: ChatEntry[]): ChatEntry[] {
  return thread.length > THREAD_MAX ? thread.slice(thread.length - THREAD_MAX) : thread;
}

/** What the person said or picked. A blank text adds nothing. */
export function addYou(thread: ChatEntry[], text: string, spoken = false): ChatEntry[] {
  const said = text.trim();
  if (!said) return thread;
  return bounded([...thread, { id: nextId(thread), who: "you", text: said, spoken }]);
}

/** Dalila's reply, as the API wrote it. */
export function addReply(thread: ChatEntry[], reply: Reply): ChatEntry[] {
  return bounded([...thread, { id: nextId(thread), who: "dalila", reply }]);
}

export function addError(thread: ChatEntry[], error: ChatError): ChatEntry[] {
  return bounded([...thread, { id: nextId(thread), who: "error", error }]);
}

/** The id of the last reply: only its buttons can still be pressed, older ones are history. */
export function latestReplyId(thread: ChatEntry[]): number | null {
  for (let i = thread.length - 1; i >= 0; i -= 1) {
    const entry = thread[i];
    if (entry.who === "dalila") return entry.id;
  }
  return null;
}

/**
 * Whether a reply carries a ranking to draw: lots, or an honest "none found". A question step (governorate, zone,
 * area) shows no lot area at all, so "nothing matches" never appears before a search was made.
 */
export function showsLots(reply: Reply): boolean {
  return reply.ranked.length > 0 || reply.outcome === "none_found" || reply.outcome === "ranked" || reply.outcome === "fewer_than_three";
}

/** Dalila's mood from what the screen is doing, the most immediate first. */
export function moodFor(input: {
  micListening: boolean;
  waiting: boolean;
  playing: boolean;
  last: ChatEntry | undefined;
}): DalilaMood {
  if (input.micListening) return "listening";
  if (input.waiting) return "thinking";
  if (input.playing) return "speaking";
  const last = input.last;
  if (last?.who === "dalila" && last.reply.ranked.length > 0) return "happy";
  return "idle";
}
