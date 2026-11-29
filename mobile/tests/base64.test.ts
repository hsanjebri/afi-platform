import { describe, expect, it } from "vitest";

import { decodeBase64 } from "../lib/base64";
import { encodeWav, wavInfo } from "../lib/wav";

const toBase64 = (bytes: Uint8Array) => Buffer.from(bytes).toString("base64");

describe("decodeBase64", () => {
  it("is null for an empty text", () => {
    expect(decodeBase64("")).toBeNull();
  });

  it("decodes with 0, 1 and 2 padding characters", () => {
    expect(Array.from(decodeBase64("AQID")!)).toEqual([1, 2, 3]);
    expect(Array.from(decodeBase64("AQI=")!)).toEqual([1, 2]);
    expect(Array.from(decodeBase64("AQ==")!)).toEqual([1]);
  });

  it("is null for a character outside the alphabet, a bad length or a misplaced padding", () => {
    expect(decodeBase64("AQI$")).toBeNull();
    expect(decodeBase64("AQI")).toBeNull();
    expect(decodeBase64("AQ=A")).toBeNull();
    expect(decodeBase64("A===")).toBeNull();
    expect(decodeBase64("AQID\n")).toBeNull();
    expect(decodeBase64("data:audio/wav;base64,AQID")).toBeNull();
  });

  it("gives back a WAV whose size is the header plus its data bytes", () => {
    const wav = new Uint8Array(encodeWav(new Float32Array(480).fill(0.1)));
    const bytes = decodeBase64(toBase64(wav))!;
    expect(bytes.byteLength).toBe(44 + wavInfo(bytes.buffer as ArrayBuffer)!.dataBytes);
    expect(Array.from(bytes)).toEqual(Array.from(wav));
  });
});
