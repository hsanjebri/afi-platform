import { describe, expect, it } from "vitest";

import {
  countdownRemaining,
  HANDS_FREE_CONFIRM_MS,
  initialVad,
  isSpeech,
  MAX_UTTERANCE_MS,
  tooLong,
  vadStep,
  VAD_END_SILENCE_MS,
  VAD_RMS_THRESHOLD,
  VAD_START_MS,
  type VadEvent,
  type VadState,
} from "../lib/voice";

const LOUD = 0.2;
const QUIET = 0;

/** Feeds `count` frames of `ms` and returns the final state and the events seen. */
function feed(state: VadState, rmsValue: number, count: number, ms = 1) {
  const events: VadEvent[] = [];
  let current = state;
  for (let i = 0; i < count; i++) {
    const step = vadStep(current, { rms: rmsValue, ms });
    current = step.state;
    if (step.event !== null) events.push(step.event);
  }
  return { state: current, events };
}

describe("vadStep start", () => {
  it("says nothing at 249 ms of speech and `started` at 250 ms", () => {
    const before = feed(initialVad(), LOUD, VAD_START_MS - 1);
    expect(before.events).toEqual([]);
    expect(before.state.phase).toBe("idle");
    const at = vadStep(before.state, { rms: LOUD, ms: 1 });
    expect(at.event).toBe("started");
    expect(at.state.phase).toBe("speaking");
  });

  it("does not start on one isolated loud frame between silences", () => {
    let result = feed(initialVad(), QUIET, 10, 20);
    result = feed(result.state, LOUD, 1, 20);
    result = feed(result.state, QUIET, 1, 20);
    result = feed(result.state, LOUD, 1, 20);
    expect(result.events).toEqual([]);
    expect(result.state.phase).toBe("idle");
    expect(result.state.aboveMs).toBe(20);
  });

  it("counts the speech of whole frames, not frames: 5 frames of 50 ms start", () => {
    expect(feed(initialVad(), LOUD, 4, 50).events).toEqual([]);
    expect(feed(initialVad(), LOUD, 5, 50).events).toEqual(["started"]);
  });
});

describe("vadStep end", () => {
  const speaking = feed(initialVad(), LOUD, VAD_START_MS).state;

  it("says nothing at 699 ms of silence and `ended` at 700 ms", () => {
    const before = feed(speaking, QUIET, VAD_END_SILENCE_MS - 1);
    expect(before.events).toEqual([]);
    expect(before.state.phase).toBe("speaking");
    const at = vadStep(before.state, { rms: QUIET, ms: 1 });
    expect(at.event).toBe("ended");
    expect(at.state.phase).toBe("ended");
  });

  it("a word during the silence restarts the silence count", () => {
    let result = feed(speaking, QUIET, 600);
    result = feed(result.state, LOUD, 1);
    result = feed(result.state, QUIET, 600);
    expect(result.events).toEqual([]);
    expect(result.state.phase).toBe("speaking");
  });

  it("is final: more frames after `ended` give no event until a reset", () => {
    const ended = feed(speaking, QUIET, VAD_END_SILENCE_MS).state;
    expect(feed(ended, LOUD, 1000).events).toEqual([]);
    expect(feed(ended, LOUD, 1000).state.phase).toBe("ended");
    expect(feed(initialVad(), LOUD, VAD_START_MS).events).toEqual(["started"]);
  });
});

describe("threshold", () => {
  it("0.0199 is below the threshold and 0.02 is at it", () => {
    expect(VAD_RMS_THRESHOLD).toBe(0.02);
    expect(isSpeech(0.0199)).toBe(false);
    expect(isSpeech(0.02)).toBe(true);
  });
});

describe("tooLong", () => {
  it("is false at 29 999 ms and true at 30 000 ms", () => {
    expect(MAX_UTTERANCE_MS).toBe(30000);
    expect(tooLong(29_999)).toBe(false);
    expect(tooLong(30_000)).toBe(true);
    expect(tooLong(45_000)).toBe(true);
    expect(tooLong(5, 5)).toBe(true);
  });
});

describe("countdownRemaining", () => {
  it("starts at the whole 3 s window, ends at 0 and is never negative", () => {
    expect(HANDS_FREE_CONFIRM_MS).toBe(3000);
    expect(countdownRemaining(1000, 1000)).toBe(3000);
    expect(countdownRemaining(1000, 2000)).toBe(2000);
    expect(countdownRemaining(1000, 3999)).toBe(1);
    expect(countdownRemaining(1000, 4000)).toBe(0);
    expect(countdownRemaining(1000, 9000)).toBe(0);
  });

  it("a clock that goes back never gives more than the window", () => {
    expect(countdownRemaining(5000, 4000)).toBe(3000);
  });
});
