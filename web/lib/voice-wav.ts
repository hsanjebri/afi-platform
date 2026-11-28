/**
 * Push to talk (#61), browser side: the microphone's float samples turned into the clip the platform accepts,
 * a mono 16-bit WAV at 16 kHz. Pure functions, no audio API here, so they are tested in Node.
 */

export const VOICE_SAMPLE_RATE = 16000;
/** The consent notice version the voice panels show; equals VOICE_CONSENT_NOTICE_VERSION on the platform. */
export const VOICE_NOTICE_VERSION = "v1";
/** The longest clip sent: the platform refuses more than `max_utterance_s` (30 s by default). */
export const VOICE_MAX_SECONDS = 30;

/** Joins the recorded chunks into one buffer. */
export function concatChunks(chunks: readonly Float32Array[]): Float32Array {
  const total = chunks.reduce((n, c) => n + c.length, 0);
  const out = new Float32Array(total);
  let offset = 0;
  for (const c of chunks) {
    out.set(c, offset);
    offset += c.length;
  }
  return out;
}

/** Averages the input samples falling into each output sample (a box filter), from `fromRate` down to `toRate`. */
export function downsample(input: Float32Array, fromRate: number, toRate = VOICE_SAMPLE_RATE): Float32Array {
  if (fromRate <= 0 || toRate <= 0) throw new RangeError("rates must be positive");
  if (fromRate === toRate) return input.slice();
  if (fromRate < toRate) throw new RangeError("upsampling is not supported");
  const ratio = fromRate / toRate;
  const length = Math.floor(input.length / ratio);
  const out = new Float32Array(length);
  for (let i = 0; i < length; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.min(input.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    for (let j = start; j < end; j++) sum += input[j];
    out[i] = end > start ? sum / (end - start) : 0;
  }
  return out;
}

/** Float samples in [-1, 1] (clipped) as signed 16-bit little-endian PCM in a RIFF WAV header. */
export function encodeWav(samples: Float32Array, sampleRate = VOICE_SAMPLE_RATE): ArrayBuffer {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const text = (offset: number, s: string) => [...s].forEach((ch, i) => view.setUint8(offset + i, ch.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  text(8, "WAVE");
  text(12, "fmt ");
  view.setUint32(16, 16, true); // PCM chunk size
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // byte rate
  view.setUint16(32, 2, true); // block align
  view.setUint16(34, 16, true); // bits per sample
  text(36, "data");
  view.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return buffer;
}

/** The clip to send for what was recorded, cut to VOICE_MAX_SECONDS; null when nothing was recorded. */
export function clipFromChunks(chunks: readonly Float32Array[], inputRate: number): ArrayBuffer | null {
  const samples = downsample(concatChunks(chunks), inputRate);
  if (samples.length === 0) return null;
  return encodeWav(samples.subarray(0, VOICE_MAX_SECONDS * VOICE_SAMPLE_RATE));
}
