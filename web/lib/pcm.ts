/**
 * PCM helpers for the push-to-talk turn (#61). Pure: no browser API, no audio device. The platform accepts mono 16-bit
 * WAV at 8 or 16 kHz, so a browser capture (usually 44.1 or 48 kHz) is brought down to 16 kHz before it is sent.
 */

export const TARGET_RATE = 16000;
const WAV_HEADER_BYTES = 44;

/** Float samples in [-1, 1] to signed 16-bit: out-of-range values are clamped, never wrapped. */
export function floatTo16(samples: Float32Array): Int16Array {
  const out = new Int16Array(samples.length);
  for (let i = 0; i < samples.length; i++) {
    const v = Math.max(-1, Math.min(1, samples[i]));
    out[i] = Math.round(v < 0 ? v * 32768 : v * 32767);
  }
  return out;
}

/**
 * Bring a capture down to `toRate` by averaging each output window (a box filter, so higher frequencies do not fold
 * back as noise). The output has floor(n * toRate / fromRate) samples. A rate below the target cannot be raised: throws.
 */
export function downsample(input: Float32Array, fromRate: number, toRate = TARGET_RATE): Float32Array {
  if (!(fromRate > 0) || !(toRate > 0)) throw new RangeError("sample rates must be positive");
  if (fromRate < toRate) throw new RangeError(`cannot upsample from ${fromRate} to ${toRate}`);
  if (fromRate === toRate) return new Float32Array(input);
  const length = Math.floor((input.length * toRate) / fromRate);
  const ratio = fromRate / toRate;
  const out = new Float32Array(length);
  for (let i = 0; i < length; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.min(input.length, Math.max(start + 1, Math.floor((i + 1) * ratio)));
    let sum = 0;
    for (let j = start; j < end; j++) sum += input[j];
    out[i] = sum / (end - start);
  }
  return out;
}

/** A mono 16-bit little-endian WAV: the 44-byte RIFF header, then the samples. */
export function encodeWav(pcm: Int16Array, rate: number): ArrayBuffer {
  const dataBytes = pcm.length * 2;
  const buffer = new ArrayBuffer(WAV_HEADER_BYTES + dataBytes);
  const view = new DataView(buffer);
  const text = (offset: number, value: string) => {
    for (let i = 0; i < value.length; i++) view.setUint8(offset + i, value.charCodeAt(i));
  };
  text(0, "RIFF");
  view.setUint32(4, 36 + dataBytes, true);
  text(8, "WAVE");
  text(12, "fmt ");
  view.setUint32(16, 16, true); // fmt chunk size
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * 2, true); // byte rate
  view.setUint16(32, 2, true); // block align
  view.setUint16(34, 16, true); // bits per sample
  text(36, "data");
  view.setUint32(40, dataBytes, true);
  for (let i = 0; i < pcm.length; i++) view.setInt16(WAV_HEADER_BYTES + i * 2, pcm[i], true);
  return buffer;
}

/** The most samples a turn of `maxSeconds` may hold at `rate`. */
export function maxSamples(maxSeconds: number, rate = TARGET_RATE): number {
  return Math.floor(maxSeconds * rate);
}
