import { describe, expect, it } from "vitest";

import { createCapture, createSendGuard, PRE_ROLL_MS } from "../lib/capture";
import { wavInfo } from "../lib/wav";

const RATE = 16000;
const frame = (ms: number, level: number, rate = RATE) => new Float32Array(Math.round((ms / 1000) * rate)).fill(level);
const LOUD = 0.2;

describe("push to talk capture", () => {
  it("keeps everything until the cap: no event at 29 990 ms, too_long at 30 000 ms", () => {
    const capture = createCapture("push_to_talk");
    let last = null;
    for (let i = 0; i < 2999; i++) last = capture.push(frame(10, 0.01), RATE);
    expect(last).toBeNull();
    expect(capture.keptMs()).toBeCloseTo(29_990, 3);
    expect(capture.push(frame(10, 0.01), RATE)).toBe("too_long");
  });

  it("cuts the clip to 30 s whatever was captured", () => {
    const capture = createCapture("push_to_talk");
    for (let i = 0; i < 40; i++) capture.push(frame(1000, 0.01), RATE);
    expect(wavInfo(capture.clip()!)?.dataBytes).toBe(960_000);
  });

  it("has no clip before any frame, and none after reset", () => {
    const capture = createCapture("push_to_talk");
    expect(capture.clip()).toBeNull();
    capture.push(frame(100, 0.1), RATE);
    expect(capture.clip()).not.toBeNull();
    capture.reset();
    expect(capture.clip()).toBeNull();
    expect(capture.keptMs()).toBe(0);
  });

  it("brings a 48 kHz capture down to 16 kHz in the clip", () => {
    const capture = createCapture("push_to_talk");
    capture.push(frame(1000, 0.1, 48000), 48000);
    expect(wavInfo(capture.clip()!)).toEqual({ channels: 1, sampleRate: 16000, bitsPerSample: 16, dataBytes: 32_000 });
  });

  it("ignores an empty frame", () => {
    const capture = createCapture("push_to_talk");
    expect(capture.push(new Float32Array(0), RATE)).toBeNull();
    expect(capture.clip()).toBeNull();
  });
});

describe("hands free capture", () => {
  it("keeps only a pre-roll while nobody speaks", () => {
    const capture = createCapture("hands_free");
    for (let i = 0; i < 200; i++) expect(capture.push(frame(50, 0), RATE)).toBeNull(); // 10 s of silence
    expect(capture.keptMs()).toBeLessThanOrEqual(PRE_ROLL_MS + 50);
    expect(capture.keptMs()).toBeGreaterThanOrEqual(PRE_ROLL_MS - 50);
  });

  it("says started after 250 ms of speech and ended after 700 ms of silence, then holds the whole utterance", () => {
    const capture = createCapture("hands_free");
    for (let i = 0; i < 10; i++) capture.push(frame(50, 0), RATE);
    const events = [];
    for (let i = 0; i < 4; i++) events.push(capture.push(frame(50, LOUD), RATE));
    expect(events).toEqual([null, null, null, null]);
    expect(capture.push(frame(50, LOUD), RATE)).toBe("started");
    for (let i = 0; i < 20; i++) capture.push(frame(50, LOUD), RATE);
    let ended = null;
    let frames = 0;
    while (ended === null && frames < 100) {
      ended = capture.push(frame(50, 0), RATE);
      frames += 1;
    }
    expect(ended).toBe("ended");
    expect(frames).toBe(14); // 14 x 50 ms = 700 ms
    const info = wavInfo(capture.clip()!)!;
    expect(info.dataBytes / 2 / RATE).toBeGreaterThan(1.5); // pre-roll + speech + trailing silence
  });

  it("an isolated loud frame does not start an utterance", () => {
    const capture = createCapture("hands_free");
    expect(capture.push(frame(50, LOUD), RATE)).toBeNull();
    for (let i = 0; i < 10; i++) expect(capture.push(frame(50, 0), RATE)).toBeNull();
  });

  it("cuts a monologue at 30 s", () => {
    const capture = createCapture("hands_free");
    let event = null;
    let seconds = 0;
    while (event !== "too_long" && seconds < 40) {
      event = capture.push(frame(1000, LOUD), RATE) === "too_long" ? "too_long" : null;
      seconds += 1;
    }
    expect(seconds).toBe(30);
    expect(wavInfo(capture.clip()!)?.dataBytes).toBe(960_000);
  });
});

describe("send guard", () => {
  it("lets exactly one send through per arming, so a timer and a tap together send once", () => {
    const guard = createSendGuard();
    expect(guard.take()).toBe(false); // nothing to send yet
    guard.arm();
    expect(guard.take()).toBe(true);
    expect(guard.take()).toBe(false);
    guard.arm();
    guard.disarm(); // cancelled
    expect(guard.take()).toBe(false);
  });
});
