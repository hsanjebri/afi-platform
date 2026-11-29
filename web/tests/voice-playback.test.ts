import { describe, expect, it, vi } from "vitest";
import { playReplyAudio } from "@/lib/voice-playback";

describe("playReplyAudio", () => {
  it("plays wav and mpeg from a data url", () => {
    for (const mime of ["audio/wav", "audio/mpeg"]) {
      const play = vi.fn().mockResolvedValue(undefined);
      const make = vi.fn(() => ({ play }));
      expect(playReplyAudio("QUJD", mime, make)).toBe(true);
      expect(make).toHaveBeenCalledWith(`data:${mime};base64,QUJD`);
      expect(play).toHaveBeenCalledOnce();
    }
  });

  it("refuses another mime without building audio", () => {
    const make = vi.fn(() => ({ play: vi.fn() }));
    for (const mime of ["audio/ogg", "text/html", "", null, undefined]) {
      expect(playReplyAudio("QUJD", mime, make)).toBe(false);
    }
    expect(make).not.toHaveBeenCalled();
  });

  it("refuses an empty payload", () => {
    const make = vi.fn(() => ({ play: vi.fn() }));
    expect(playReplyAudio("", "audio/wav", make)).toBe(false);
    expect(playReplyAudio(null, "audio/wav", make)).toBe(false);
    expect(make).not.toHaveBeenCalled();
  });

  it("does not throw when play is rejected, and the rejection is handled", async () => {
    const play = vi.fn().mockRejectedValue(new Error("blocked"));
    expect(() => playReplyAudio("QUJD", "audio/wav", () => ({ play }))).not.toThrow();
    await Promise.resolve();
  });

  it("returns false when play throws synchronously", () => {
    const make = () => ({
      play: () => {
        throw new Error("boom");
      },
    });
    expect(playReplyAudio("QUJD", "audio/wav", make)).toBe(false);
  });
});
