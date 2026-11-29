import { describe, expect, it } from "vitest";

import {
  clipToWav,
  downsample,
  encodeWav,
  pcm16ToFloat32,
  rms,
  toMono,
  VOICE_MAX_SECONDS,
  VOICE_SAMPLE_RATE,
  wavInfo,
} from "../lib/wav";
import { VAD_RMS_THRESHOLD } from "../lib/voice";

/** Little-endian int16 bytes, written byte by byte so the test does not rely on the platform's endianness. */
function pcm16(values: number[]): ArrayBuffer {
  const bytes = new Uint8Array(values.length * 2);
  values.forEach((v, i) => {
    const u = v < 0 ? v + 0x10000 : v;
    bytes[i * 2] = u & 0xff;
    bytes[i * 2 + 1] = (u >> 8) & 0xff;
  });
  return bytes.buffer;
}

const MAX_BODY_BYTES = 1_100_000; // platform/modules/voice/adapters/http.py

describe("pcm16ToFloat32", () => {
  it("reads -32768, 0 and 32767 as -1, 0 and about 0.99997", () => {
    const out = pcm16ToFloat32(pcm16([-32768, 0, 32767]))!;
    expect(out[0]).toBe(-1);
    expect(out[1]).toBe(0);
    expect(out[2]).toBeCloseTo(0.99997, 5);
  });

  it("reads little-endian: bytes 0x00 0x01 are 256, not 1", () => {
    expect(pcm16ToFloat32(new Uint8Array([0x00, 0x01]).buffer)![0]).toBe(256 / 32768);
  });

  it("returns null for an odd byte length and an empty array for no bytes", () => {
    expect(pcm16ToFloat32(new ArrayBuffer(3))).toBeNull();
    expect(pcm16ToFloat32(new ArrayBuffer(0))).toHaveLength(0);
  });
});

describe("encodeWav and wavInfo", () => {
  it("writes a mono 16-bit 16 kHz header whose data size is samples * 2", () => {
    const wav = encodeWav(new Float32Array(1234));
    expect(wavInfo(wav)).toEqual({ channels: 1, sampleRate: 16000, bitsPerSample: 16, dataBytes: 2468 });
    expect(wav.byteLength).toBe(44 + 2468);
  });

  it("clips samples outside [-1, 1] and keeps full scale", () => {
    const view = new DataView(encodeWav(new Float32Array([2, -2, 1, -1])));
    expect([44, 46, 48, 50].map((o) => view.getInt16(o, true))).toEqual([32767, -32768, 32767, -32768]);
  });

  it("wavInfo is null for bytes that are not a PCM WAV", () => {
    expect(wavInfo(new ArrayBuffer(4))).toBeNull();
    expect(wavInfo(new Uint8Array(64).buffer)).toBeNull();
    const notPcm = new DataView(encodeWav(new Float32Array(2)));
    notPcm.setUint16(20, 3, true); // float format
    expect(wavInfo(notPcm.buffer)).toBeNull();
  });
});

describe("downsample", () => {
  it("brings 48 000 samples at 48 kHz to 16 000 at 16 kHz", () => {
    expect(downsample(new Float32Array(48000), 48000)).toHaveLength(16000);
  });

  it("averages the samples of each output sample", () => {
    expect(Array.from(downsample(new Float32Array([0, 0.3, 0.6, 0.9, 0.3, 0.6]), 48000))).toEqual([
      expect.closeTo(0.3, 6),
      expect.closeTo(0.6, 6),
    ]);
  });

  it("copies when the rates are equal, and refuses to go up", () => {
    const input = new Float32Array([0.1, 0.2]);
    const copy = downsample(input, 16000);
    expect(Array.from(copy)).toEqual(Array.from(input));
    expect(copy).not.toBe(input);
    expect(() => downsample(input, 8000)).toThrow(RangeError);
    expect(() => downsample(input, 0)).toThrow(RangeError);
  });
});

describe("toMono", () => {
  it("averages interleaved stereo and copies mono", () => {
    expect(Array.from(toMono(new Float32Array([1, 0, 0.5, 0.5]), 2))).toEqual([0.5, 0.5]);
    expect(Array.from(toMono(new Float32Array([0.25, 0.75]), 1))).toEqual([0.25, 0.75]);
    expect(() => toMono(new Float32Array(2), 0)).toThrow(RangeError);
  });
});

describe("rms", () => {
  it("is 0 for silence and nothing, 1 for full scale", () => {
    expect(rms(new Float32Array(100))).toBe(0);
    expect(rms(new Float32Array(0))).toBe(0);
    expect(rms(new Float32Array(100).fill(1))).toBe(1);
    expect(rms(new Float32Array(100).fill(-1))).toBe(1);
  });

  it("is the amplitude of a constant signal, and separates int16 655 from 656 around the 0.02 VAD threshold", () => {
    // float32 cannot hold 0.02 exactly (it rounds just below), so the boundary is read on real int16 samples
    expect(rms(new Float32Array(10).fill(0.0199))).toBeCloseTo(0.0199, 6);
    const below = rms(pcm16ToFloat32(pcm16(Array(10).fill(655)))!); // 0.019989
    const above = rms(pcm16ToFloat32(pcm16(Array(10).fill(656)))!); // 0.020020
    expect(below).toBeLessThan(VAD_RMS_THRESHOLD);
    expect(above).toBeGreaterThanOrEqual(VAD_RMS_THRESHOLD);
  });
});

describe("clipToWav", () => {
  it("is null when nothing was recorded", () => {
    expect(clipToWav([], 48000)).toBeNull();
    expect(clipToWav([new Float32Array(0)], 16000)).toBeNull();
    expect(clipToWav([new Float32Array(2)], 48000)).toBeNull(); // less than one 16 kHz sample
  });

  it("keeps exactly 30 s: 960 000 data bytes and a 44-byte header", () => {
    const wav = clipToWav([new Float32Array(VOICE_MAX_SECONDS * VOICE_SAMPLE_RATE)], 16000)!;
    expect(wav.byteLength).toBe(960_044);
    expect(wavInfo(wav)?.dataBytes).toBe(960_000);
  });

  it("cuts 30 s plus one sample back to 960 000 data bytes", () => {
    const wav = clipToWav([new Float32Array(VOICE_MAX_SECONDS * VOICE_SAMPLE_RATE + 1)], 16000)!;
    expect(wavInfo(wav)?.dataBytes).toBe(960_000);
  });

  it("joins the chunks in order", () => {
    const wav = clipToWav([new Float32Array([0.5]), new Float32Array([-0.5])], 16000)!;
    const view = new DataView(wav);
    expect(view.getInt16(44, true)).toBeGreaterThan(0);
    expect(view.getInt16(46, true)).toBeLessThan(0);
  });

  it("brings 30 s of 48 kHz stereo under the platform's body limit, at 16 kHz mono", () => {
    // 30 s of stereo at 48 kHz is 5.76 MB of PCM16: the cap must apply to what is encoded
    const stereo = pcm16Chunk(48000 * 2 * 30);
    const mono = toMono(pcm16ToFloat32(stereo)!, 2);
    const wav = clipToWav([mono], 48000)!;
    expect(wavInfo(wav)).toEqual({ channels: 1, sampleRate: 16000, bitsPerSample: 16, dataBytes: 960_000 });
    expect(wav.byteLength).toBeLessThan(MAX_BODY_BYTES);
    // and a 60 s recording is still cut to 30 s
    const long = clipToWav([new Float32Array(48000 * 60)], 48000)!;
    expect(wav.byteLength).toBe(long.byteLength);
  });

  it("throws on an input rate the platform cannot take without upsampling", () => {
    expect(() => clipToWav([new Float32Array(10)], 8000)).toThrow(RangeError);
  });
});

function pcm16Chunk(samples: number): ArrayBuffer {
  return new ArrayBuffer(samples * 2);
}
