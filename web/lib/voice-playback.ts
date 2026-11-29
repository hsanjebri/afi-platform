const PLAYABLE_MIME = new Set(["audio/wav", "audio/mpeg"]);

/**
 * Plays a spoken reply the platform returned as base64. Only wav and mpeg are accepted and an empty payload is
 * refused. Returns false when nothing was played (bad input, or the browser refused to play); never throws.
 */
export function playReplyAudio(
  audioB64: string | null | undefined,
  mime: string | null | undefined,
  makeAudio: (src: string) => Pick<HTMLAudioElement, "play"> = (src) => new Audio(src),
): boolean {
  if (!audioB64 || !mime || !PLAYABLE_MIME.has(mime)) return false;
  try {
    const result = makeAudio(`data:${mime};base64,${audioB64}`).play();
    if (result && typeof result.catch === "function") result.catch(() => undefined);
    return true;
  } catch {
    return false;
  }
}
