/**
 * Hands-free and push to talk (#37), phone side: the microphone's 16-bit PCM turned into the clip the platform
 * accepts, a mono 16-bit WAV at 16 kHz, cut to 30 s. Mirror of web/lib/voice-wav.ts, pure functions with no audio
 * API, so they are tested in Node. Audio only: no business fact is computed here.
 */

export const VOICE_SAMPLE_RATE = 16000;
/** The longest clip sent: the platform refuses more than `max_utterance_s` (30 s by default). */
export const VOICE_MAX_SECONDS = 30;

/** Signed 16-bit little-endian PCM as floats in [-1, 1); an odd byte length is not PCM16, so `null`. */
export function pcm16ToFloat32(data: ArrayBuffer): Float32Array | null {
  if (data.byteLength % 2 !== 0) return null;
  const view = new DataView(data);
  const out = new Float32Array(data.byteLength / 2);
  for (let i = 0; i < out.length; i++) out[i] = view.getInt16(i * 2, true) / 0x8000;
  return out;
}

/** Interleaved channels averaged into one: the platform wants mono. One channel is returned as a copy. */
export function toMono(samples: Float32Array, channels: number): Float32Array {
  if (!Number.isInteger(channels) || channels < 1) throw new RangeError("channels must be a positive integer");
  if (channels === 1) return samples.slice();
  const length = Math.floor(samples.length / channels);
  const out = new Float32Array(length);
  for (let i = 0; i < length; i++) {
    let sum = 0;
    for (let c = 0; c < channels; c++) sum += samples[i * channels + c];
    out[i] = sum / channels;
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

/** Float samples in [-1, 1] (clipped) as signed 16-bit little-endian PCM in a RIFF WAV header, mono. */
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

export interface WavInfo {
  channels: number;
  sampleRate: number;
  bitsPerSample: number;
  dataBytes: number;
}

/** What a PCM WAV header says; `null` when the bytes are not a RIFF/WAVE PCM file with a `fmt ` and a `data` chunk. */
export function wavInfo(bytes: ArrayBuffer): WavInfo | null {
  if (bytes.byteLength < 12) return null;
  const view = new DataView(bytes);
  const tag = (offset: number) => String.fromCharCode(...[0, 1, 2, 3].map((i) => view.getUint8(offset + i)));
  if (tag(0) !== "RIFF" || tag(8) !== "WAVE") return null;
  let format: Omit<WavInfo, "dataBytes"> | null = null;
  let offset = 12;
  while (offset + 8 <= bytes.byteLength) {
    const size = view.getUint32(offset + 4, true);
    const id = tag(offset);
    if (id === "fmt " && offset + 8 + 16 <= bytes.byteLength) {
      if (view.getUint16(offset + 8, true) !== 1) return null; // not PCM
      format = {
        channels: view.getUint16(offset + 10, true),
        sampleRate: view.getUint32(offset + 12, true),
        bitsPerSample: view.getUint16(offset + 22, true),
      };
    } else if (id === "data") {
      return format === null ? null : { ...format, dataBytes: size };
    }
    offset += 8 + size + (size % 2);
  }
  return null;
}

/** Root mean square of the samples: 0 for silence or nothing, 1 for a full-scale square wave. */
export function rms(samples: Float32Array): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}

/**
 * The clip to send for what was recorded: mono float chunks joined, brought down to 16 kHz and cut to
 * VOICE_MAX_SECONDS **before** encoding, so the body never exceeds the platform's limit; `null` when nothing was
 * recorded. Throws RangeError when the input rate is below 16 kHz (the platform takes no upsampled audio from us).
 */
export function clipToWav(chunks: readonly Float32Array[], inputRate: number): ArrayBuffer | null {
  const total = chunks.reduce((n, c) => n + c.length, 0);
  const joined = new Float32Array(total);
  let offset = 0;
  for (const c of chunks) {
    joined.set(c, offset);
    offset += c.length;
  }
  const samples = downsample(joined, inputRate);
  if (samples.length === 0) return null;
  return encodeWav(samples.subarray(0, VOICE_MAX_SECONDS * VOICE_SAMPLE_RATE));
}
