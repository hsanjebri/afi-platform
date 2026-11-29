/**
 * One utterance being captured from the microphone's frames (#37): push to talk keeps everything until release,
 * hands free keeps a short pre-roll and lets the voice activity detector find where the words start and end.
 * Pure: the hook feeds it mono float frames and acts on the event it returns.
 */
import { initialVad, MAX_UTTERANCE_MS, tooLong, vadStep, type VadState } from "./voice";
import { clipToWav, rms } from "./wav";

export type CaptureMode = "push_to_talk" | "hands_free";
export type CaptureEvent = "started" | "ended" | "too_long" | null;

/** Audio kept before the detector says the words started, so the first syllable is not cut. */
export const PRE_ROLL_MS = 500;

export interface Capture {
  /** One mono frame at `rate` Hz; the event says what the frame changed. */
  push(samples: Float32Array, rate: number): CaptureEvent;
  /** The clip of what was captured (16 kHz mono WAV, at most 30 s); `null` when there is nothing. */
  clip(): ArrayBuffer | null;
  /** Milliseconds of audio currently kept. */
  keptMs(): number;
  /** Drops everything: the audio is not kept past its use. */
  reset(): void;
}

export function createCapture(mode: CaptureMode): Capture {
  let chunks: Float32Array[] = [];
  let rate = 0;
  let keptSamples = 0;
  let vad: VadState = initialVad();

  const keptMs = () => (rate === 0 ? 0 : (keptSamples / rate) * 1000);

  function dropPreRoll() {
    // idle in hands free: keep only the last PRE_ROLL_MS
    while (chunks.length > 1 && ((keptSamples - chunks[0].length) / rate) * 1000 >= PRE_ROLL_MS) {
      keptSamples -= chunks[0].length;
      chunks = chunks.slice(1);
    }
  }

  return {
    push(samples, frameRate) {
      if (samples.length === 0 || frameRate <= 0) return null;
      rate = frameRate;
      chunks.push(samples);
      keptSamples += samples.length;
      if (mode === "push_to_talk") return tooLong(keptMs(), MAX_UTTERANCE_MS) ? "too_long" : null;
      const ms = (samples.length / frameRate) * 1000;
      const step = vadStep(vad, { rms: rms(samples), ms });
      vad = step.state;
      if (vad.phase === "idle") dropPreRoll();
      if (step.event === "ended") return "ended";
      if (tooLong(keptMs(), MAX_UTTERANCE_MS)) return "too_long";
      return step.event;
    },
    clip: () => (chunks.length === 0 ? null : clipToWav(chunks, rate)),
    keptMs,
    reset() {
      chunks = [];
      rate = 0;
      keptSamples = 0;
      vad = initialVad();
    },
  };
}

/** "One utterance, one send": armed once a transcript is shown, it lets exactly one send through. */
export function createSendGuard() {
  let armed = false;
  return {
    arm() {
      armed = true;
    },
    /** True once per arming; a second call (a timer and a tap together) is refused. */
    take(): boolean {
      if (!armed) return false;
      armed = false;
      return true;
    },
    disarm() {
      armed = false;
    },
  };
}
