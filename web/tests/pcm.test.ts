import { describe, expect, it } from "vitest";
import { TARGET_RATE, downsample, encodeWav, floatTo16, maxSamples } from "@/lib/pcm";

describe("floatTo16", () => {
  it("maps the full scale and clamps beyond it", () => {
    const out = floatTo16(new Float32Array([1, -1, 1.5, -1.5, 0]));
    expect(Array.from(out)).toEqual([32767, -32768, 32767, -32768, 0]);
  });

  it("rounds to the nearest step and keeps the sign", () => {
    const out = floatTo16(new Float32Array([0.5, -0.5]));
    expect(Array.from(out)).toEqual([Math.round(0.5 * 32767), Math.round(-0.5 * 32768)]);
  });
});

describe("downsample", () => {
  const ramp = (n: number) => Float32Array.from({ length: n }, (_, i) => i / n);

  it("brings 48 kHz and 44.1 kHz to exactly one second at 16 kHz", () => {
    expect(downsample(ramp(48000), 48000).length).toBe(16000);
    expect(downsample(ramp(44100), 44100).length).toBe(16000);
  });

  it("copies when the rate is already the target", () => {
    const input = ramp(16000);
    const out = downsample(input, 16000);
    expect(out).toEqual(input);
    expect(out).not.toBe(input);
  });

  it("floors the length at the boundary: 3 samples at 48 kHz give 1, 2 give 0", () => {
    expect(downsample(new Float32Array(3), 48000).length).toBe(1);
    expect(downsample(new Float32Array(2), 48000).length).toBe(0);
  });

  it("averages each window instead of dropping samples", () => {
    const out = downsample(Float32Array.from([0.3, 0.6, 0.9, 0.0, 0.3, 0.3]), 48000);
    expect(Array.from(out).map((v) => Number(v.toFixed(5)))).toEqual([0.6, 0.2]);
  });

  it("refuses to raise a rate", () => {
    expect(() => downsample(new Float32Array(8000), 8000)).toThrow(RangeError);
  });
});

describe("encodeWav", () => {
  it("writes the 44-byte RIFF header for mono 16-bit audio at 16 kHz", () => {
    const wav = encodeWav(new Int16Array([1, -2, 3]), 16000);
    const view = new DataView(wav);
    const ascii = (at: number) => String.fromCharCode(...[0, 1, 2, 3].map((i) => view.getUint8(at + i)));
    expect(wav.byteLength).toBe(44 + 2 * 3);
    expect([ascii(0), ascii(8), ascii(12), ascii(36)]).toEqual(["RIFF", "WAVE", "fmt ", "data"]);
    expect(view.getUint32(4, true)).toBe(36 + 6);
    expect(view.getUint16(20, true)).toBe(1); // PCM
    expect(view.getUint16(22, true)).toBe(1); // mono
    expect(view.getUint32(24, true)).toBe(16000);
    expect(view.getUint32(28, true)).toBe(32000);
    expect(view.getUint16(32, true)).toBe(2);
    expect(view.getUint16(34, true)).toBe(16);
    expect(view.getUint32(40, true)).toBe(6);
    expect([44, 46, 48].map((at) => view.getInt16(at, true))).toEqual([1, -2, 3]);
  });

  it("is 44 bytes for no samples", () => {
    expect(encodeWav(new Int16Array(0), 16000).byteLength).toBe(44);
  });
});

describe("maxSamples", () => {
  it("is 30 s at 16 kHz and floors a fraction", () => {
    expect(TARGET_RATE).toBe(16000);
    expect(maxSamples(30)).toBe(480000);
    expect(maxSamples(0.6)).toBe(9600);
    expect(maxSamples(30, 48000)).toBe(1440000);
    expect(maxSamples(0.00003)).toBe(0);
  });
});
