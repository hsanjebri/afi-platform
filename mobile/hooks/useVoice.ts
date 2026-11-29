import { requestRecordingPermissionsAsync, setAudioModeAsync, useAudioStream, type AudioStreamBuffer } from "expo-audio";
import { useCallback, useEffect, useRef, useState } from "react";
import { AppState } from "react-native";

import { allowTranscribe, consentNeeded, type DalilaClient } from "../lib/api";
import { createCapture, createSendGuard, type Capture, type CaptureMode } from "../lib/capture";
import type { ScreenError } from "../lib/copy";
import { countdownRemaining, HANDS_FREE_CONFIRM_MS } from "../lib/voice";
import { pcm16ToFloat32, toMono, VOICE_SAMPLE_RATE } from "../lib/wav";

export type VoicePhase = "idle" | "listening" | "transcribing" | "confirm";

const COUNTDOWN_TICK_MS = 100;
const WINDOW_MS = 60_000;

export interface VoiceOptions {
  client: DalilaClient | null;
  deviceId: string;
  /** The notice version the visitor accepted, `null` before. No consent, no microphone. */
  consentVersion: string | null;
  /** Show the consent notice (before the first recording, or after a 428). */
  onNeedConsent: () => void;
  /** The platform no longer has the consent: forget it so the notice is shown again. */
  onConsentRefused: () => void;
  /** The visitor confirmed these words: send them as a spoken turn (and play the answer). */
  onSend: (transcript: string) => Promise<void>;
  onError: (error: ScreenError) => void;
  /** A turn is in flight: a press or the hands-free switch does not start listening. */
  busy: boolean;
}

/**
 * Push to talk and hands free over the microphone stream. The words are always shown before they are sent
 * (#34): push to talk waits for the visitor, hands free sends after a 3 s window that can be cancelled.
 * The audio never leaves memory except as the one clip posted to the platform; the stream stops the moment the
 * app leaves the foreground. One utterance, one send.
 */
export function useVoice(options: VoiceOptions) {
  const [phase, setPhaseState] = useState<VoicePhase>("idle");
  const [transcript, setTranscript] = useState<string | null>(null);
  const [heard, setHeard] = useState<string | null>(null);
  const [countdownMs, setCountdownMs] = useState(HANDS_FREE_CONFIRM_MS);
  const [handsFree, setHandsFreeState] = useState(false);

  const opts = useRef(options);
  opts.current = options;
  const phaseRef = useRef<VoicePhase>("idle");
  const handsFreeRef = useRef(false);
  const captureRef = useRef<Capture | null>(null);
  const modeRef = useRef<CaptureMode>("push_to_talk");
  const sentAtRef = useRef<number[]>([]);
  const releasedRef = useRef(false);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const transcriptRef = useRef<string | null>(null);
  const guard = useRef(createSendGuard()).current;

  // read through a function: TypeScript would otherwise keep the phase narrowed across the awaits below
  const phaseNow = (): VoicePhase => phaseRef.current;
  const setPhase = (next: VoicePhase) => {
    phaseRef.current = next;
    setPhaseState(next);
  };
  const setHandsFree = (on: boolean) => {
    handsFreeRef.current = on;
    setHandsFreeState(on);
  };

  const { stream } = useAudioStream({
    sampleRate: VOICE_SAMPLE_RATE,
    channels: 1,
    encoding: "int16",
    onBuffer: (buffer: AudioStreamBuffer) => {
      if (phaseRef.current !== "listening" || captureRef.current === null) return;
      const pcm = pcm16ToFloat32(buffer.data);
      if (pcm === null) return;
      // the hardware may deliver 48 kHz or stereo: the buffer says what it is, the clip is brought to 16 kHz mono
      const event = captureRef.current.push(toMono(pcm, buffer.channels), buffer.sampleRate);
      if (event === "ended" || event === "too_long") void finishUtterance();
    },
  });

  const stopStream = useCallback(() => {
    try {
      stream.stop();
    } catch {
      // already stopped
    }
  }, [stream]);

  const stopTimer = () => {
    if (timerRef.current !== null) clearInterval(timerRef.current);
    timerRef.current = null;
  };

  /** Everything off, nothing kept: no stream, no audio, no pending transcript. */
  const reset = useCallback(() => {
    stopStream();
    stopTimer();
    captureRef.current?.reset();
    captureRef.current = null;
    guard.disarm();
    transcriptRef.current = null;
    setTranscript(null);
    setPhase("idle");
  }, [guard, stopStream]);

  const fail = (error: ScreenError) => {
    setHandsFree(false);
    reset();
    opts.current.onError(error);
  };

  const startListening = useCallback(
    async (mode: CaptureMode) => {
      const o = opts.current;
      if (phaseNow() !== "idle" || o.client === null || o.deviceId === "") return;
      if (consentNeeded(o.consentVersion)) {
        setHandsFree(false);
        o.onNeedConsent();
        return;
      }
      setPhase("listening"); // claimed before the awaits: a second press cannot start a second stream
      releasedRef.current = false;
      try {
        const permission = await requestRecordingPermissionsAsync();
        if (!permission.granted) return fail("permission");
        await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
        modeRef.current = mode;
        captureRef.current = createCapture(mode);
        setHeard(null);
        await stream.start();
      } catch {
        return fail("unavailable");
      }
      if (phaseNow() !== "listening") return stopStream(); // reset while the stream was starting
      if (mode === "push_to_talk" && releasedRef.current) void finishUtterance();
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [stream, stopStream],
  );

  async function finishUtterance() {
    if (phaseRef.current !== "listening") return;
    setPhase("transcribing");
    stopStream();
    const wav = captureRef.current?.clip() ?? null;
    captureRef.current?.reset();
    captureRef.current = null;
    const o = opts.current;
    if (wav === null || o.client === null) return nothingHeard();
    const now = Date.now();
    // the server allows 12 a minute per device, shared with the other calls: stop before it refuses
    sentAtRef.current = sentAtRef.current.filter((t) => now - t < WINDOW_MS);
    if (!allowTranscribe(sentAtRef.current, now)) return fail("rate_limit");
    sentAtRef.current.push(now);
    let result;
    try {
      result = await o.client.transcribe(wav, o.deviceId, o.consentVersion);
    } catch {
      return fail("network");
    }
    if (phaseNow() !== "transcribing") return; // the visitor left the app meanwhile
    if (!result.ok) {
      if (result.error === "consent") opts.current.onConsentRefused();
      return fail(result.error);
    }
    const text = result.value.text.trim();
    if (text === "") return nothingHeard();
    showTranscript(text);
  }

  function nothingHeard() {
    const again = handsFreeRef.current;
    reset();
    if (again) void startListening("hands_free");
    else opts.current.onError("nothing_heard");
  }

  function showTranscript(text: string) {
    transcriptRef.current = text;
    setTranscript(text);
    setPhase("confirm");
    guard.arm();
    if (!handsFreeRef.current) return;
    const shownAt = Date.now();
    setCountdownMs(HANDS_FREE_CONFIRM_MS);
    timerRef.current = setInterval(() => {
      const left = countdownRemaining(shownAt, Date.now());
      setCountdownMs(left);
      if (left === 0) void send();
    }, COUNTDOWN_TICK_MS);
  }

  async function send() {
    if (!guard.take()) return; // a tap and the timer together send once
    stopTimer();
    const text = transcriptRef.current;
    transcriptRef.current = null;
    setTranscript(null);
    setPhase("idle");
    if (text === null) return;
    setHeard(text);
    try {
      await opts.current.onSend(text);
    } catch {
      opts.current.onError("unavailable");
    }
    if (handsFreeRef.current && AppState.currentState === "active") void startListening("hands_free");
  }

  function cancel() {
    reset();
    if (handsFreeRef.current) void startListening("hands_free");
  }

  // nothing listens out of sight: leaving the foreground stops the stream at once and turns hands free off
  useEffect(() => {
    const subscription = AppState.addEventListener("change", (next) => {
      if (next === "active") return;
      setHandsFree(false);
      reset();
    });
    return () => {
      subscription.remove();
      reset();
    };
  }, [reset]);

  return {
    phase,
    transcript,
    heard,
    countdownMs,
    handsFree,
    /** Push to talk: pressing the button starts listening, releasing it ends the utterance. */
    pressIn: () => {
      if (!opts.current.busy) void startListening("push_to_talk");
    },
    pressOut: () => {
      releasedRef.current = true;
      if (phaseRef.current === "listening" && modeRef.current === "push_to_talk") void finishUtterance();
    },
    setHandsFreeMode: (on: boolean) => {
      if (on && opts.current.busy) return;
      setHandsFree(on);
      if (on) void startListening("hands_free");
      else if (phaseRef.current === "listening") reset();
      else stopTimer();
    },
    send: () => void send(),
    cancel,
    clearHeard: () => setHeard(null),
  };
}
