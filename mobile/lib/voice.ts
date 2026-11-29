/**
 * Hands-free listening (#37): a voice activity detector over the microphone's frames and the two clocks of the
 * screen (the 30 s cap of one utterance and the 3 s window to cancel before a spoken turn is sent).
 * Pure functions fed with frame energies and timestamps, so the boundaries are tested in Node.
 * The thresholds are recommendations, tuned on real devices; none of this is a business fact.
 */

/** A frame whose RMS reaches this counts as speech (0.02 itself counts). */
export const VAD_RMS_THRESHOLD = 0.02;
/** Speech must last this long before an utterance starts: a click or a cough is not an utterance. */
export const VAD_START_MS = 250;
/** Silence this long ends the utterance. */
export const VAD_END_SILENCE_MS = 700;
/** Hands-free: the visitor can cancel the transcript during this window before it is sent. */
export const HANDS_FREE_CONFIRM_MS = 3000;
/** One utterance is cut at this length, the most the platform accepts. */
export const MAX_UTTERANCE_MS = 30000;

export type VadState = { phase: "idle" | "speaking" | "ended"; aboveMs: number; belowMs: number };
export type VadEvent = "started" | "ended" | null;

export function initialVad(): VadState {
  return { phase: "idle", aboveMs: 0, belowMs: 0 };
}

export function isSpeech(rms: number): boolean {
  return rms >= VAD_RMS_THRESHOLD;
}

/**
 * One frame of `ms` milliseconds and energy `rms`. `idle` becomes `speaking` (event `started`) after
 * VAD_START_MS of uninterrupted speech; `speaking` becomes `ended` (event `ended`) after VAD_END_SILENCE_MS of
 * uninterrupted silence. `ended` is final: start a new utterance from `initialVad()`.
 */
export function vadStep(state: VadState, frame: { rms: number; ms: number }): { state: VadState; event: VadEvent } {
  const speech = isSpeech(frame.rms);
  if (state.phase === "idle") {
    const aboveMs = speech ? state.aboveMs + frame.ms : 0;
    if (aboveMs >= VAD_START_MS) return { state: { phase: "speaking", aboveMs, belowMs: 0 }, event: "started" };
    return { state: { phase: "idle", aboveMs, belowMs: 0 }, event: null };
  }
  if (state.phase === "speaking") {
    const belowMs = speech ? 0 : state.belowMs + frame.ms;
    if (belowMs >= VAD_END_SILENCE_MS) return { state: { phase: "ended", aboveMs: state.aboveMs, belowMs }, event: "ended" };
    return { state: { phase: "speaking", aboveMs: state.aboveMs, belowMs }, event: null };
  }
  return { state, event: null };
}

/** True once an utterance has run `maxMs` (30 s) or more: the clip is cut there. */
export function tooLong(elapsedMs: number, maxMs = MAX_UTTERANCE_MS): boolean {
  return elapsedMs >= maxMs;
}

/** Milliseconds left to cancel a transcript shown at `shownAt`: never negative, never above the window. */
export function countdownRemaining(shownAt: number, now: number, windowMs = HANDS_FREE_CONFIRM_MS): number {
  const elapsed = Math.max(0, now - shownAt);
  return Math.max(0, windowMs - elapsed);
}
