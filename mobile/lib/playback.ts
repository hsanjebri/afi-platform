/**
 * Playing Dalila's spoken reply (#37). The WAV comes as base64 in the reply: it is written to a cache file,
 * played, and deleted whatever happens. A `data:` URI is not used: it fails silently on some systems.
 * The reply's text is already on the screen when this runs, so a reply with no audio, or a playback that fails,
 * is never an error for the visitor. The audio is never kept.
 */
import { decodeBase64 } from "./base64";
import type { SpokenReply } from "./dalila";

export interface PlaybackPorts {
  /** Writes the bytes under `name` in the cache and returns the file's URI. */
  write(name: string, bytes: Uint8Array): Promise<string>;
  /** Plays the file; resolves when it ended. */
  play(uri: string): Promise<void>;
  /** Deletes the file; a failure here is ignored. */
  remove(uri: string): Promise<void>;
}

export type PlaybackOutcome = "played" | "text_only" | "failed";

/** The cache file name for an audio of this mime type; `null` for a type the screen does not play. */
export function audioFileName(mime: string | null, id: string): string | null {
  return mime === "audio/wav" ? `dalila-${id}.wav` : null;
}

/** Plays the reply's audio when it has some. Never throws: the answer is what happened. */
export async function playSpoken(
  answer: Pick<SpokenReply, "audio_b64" | "audio_mime" | "spoken">,
  ports: PlaybackPorts,
  id: string,
): Promise<PlaybackOutcome> {
  if (!answer.spoken || answer.audio_b64 === null) return "text_only";
  const name = audioFileName(answer.audio_mime, id);
  const bytes = decodeBase64(answer.audio_b64);
  if (name === null || bytes === null) return "text_only";
  let uri: string;
  try {
    uri = await ports.write(name, bytes);
  } catch {
    return "failed";
  }
  try {
    await ports.play(uri);
    return "played";
  } catch {
    return "failed";
  } finally {
    await ports.remove(uri).catch(() => undefined);
  }
}
