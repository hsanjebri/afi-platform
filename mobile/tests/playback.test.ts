import { describe, expect, it } from "vitest";

import { applyReply, INITIAL, type SpokenReply } from "../lib/dalila";
import { audioFileName, playSpoken, type PlaybackPorts } from "../lib/playback";
import { encodeWav } from "../lib/wav";
import { rankedReply } from "./reply_helpers";

const wavBase64 = Buffer.from(encodeWav(new Float32Array(160).fill(0.1))).toString("base64");

function answer(overrides: Partial<SpokenReply> = {}): SpokenReply {
  return { reply: rankedReply(), matched_choice: null, audio_b64: wavBase64, audio_mime: "audio/wav", spoken: true, ...overrides };
}

/** Ports that record what happened, in order; each step can be made to fail. */
function ports(fail: { write?: boolean; play?: boolean; remove?: boolean } = {}) {
  const log: string[] = [];
  const written: { name: string; size: number }[] = [];
  const implementation: PlaybackPorts = {
    async write(name, bytes) {
      if (fail.write) throw new Error("disk full");
      written.push({ name, size: bytes.byteLength });
      log.push("write");
      return `file:///cache/${name}`;
    },
    async play(uri) {
      log.push(`play ${uri}`);
      if (fail.play) throw new Error("no output");
    },
    async remove(uri) {
      log.push(`remove ${uri}`);
      if (fail.remove) throw new Error("gone");
    },
  };
  return { implementation, log, written };
}

describe("audioFileName", () => {
  it("names a WAV file .wav and refuses another type", () => {
    expect(audioFileName("audio/wav", "abc")).toBe("dalila-abc.wav");
    expect(audioFileName("audio/mpeg", "abc")).toBeNull();
    expect(audioFileName(null, "abc")).toBeNull();
  });
});

describe("playSpoken", () => {
  it("writes no file when there is no audio", async () => {
    const p = ports();
    expect(await playSpoken(answer({ audio_b64: null, audio_mime: null, spoken: false }), p.implementation, "1")).toBe("text_only");
    expect(await playSpoken(answer({ spoken: false }), p.implementation, "1")).toBe("text_only");
    expect(p.log).toEqual([]);
  });

  it("writes a .wav file of the decoded size, plays it, then deletes it", async () => {
    const p = ports();
    expect(await playSpoken(answer(), p.implementation, "42")).toBe("played");
    expect(p.written).toEqual([{ name: "dalila-42.wav", size: 44 + 320 }]);
    expect(p.log).toEqual(["write", "play file:///cache/dalila-42.wav", "remove file:///cache/dalila-42.wav"]);
  });

  it("deletes the file after a failed play, and the reply stays on screen", async () => {
    const reply = rankedReply();
    const screen = applyReply(INITIAL, reply);
    const p = ports({ play: true });
    await expect(playSpoken(answer({ reply }), p.implementation, "7")).resolves.toBe("failed");
    expect(p.log).toEqual(["write", "play file:///cache/dalila-7.wav", "remove file:///cache/dalila-7.wav"]);
    expect(screen.reply).toBe(reply);
  });

  it("does not throw when the file cannot be written or deleted", async () => {
    await expect(playSpoken(answer(), ports({ write: true }).implementation, "1")).resolves.toBe("failed");
    await expect(playSpoken(answer(), ports({ remove: true }).implementation, "1")).resolves.toBe("played");
  });

  it("plays nothing for an audio of another type or a corrupt base64", async () => {
    const p = ports();
    expect(await playSpoken(answer({ audio_mime: "audio/mpeg" }), p.implementation, "1")).toBe("text_only");
    expect(await playSpoken(answer({ audio_b64: "not base64!" }), p.implementation, "1")).toBe("text_only");
    expect(p.log).toEqual([]);
  });
});
