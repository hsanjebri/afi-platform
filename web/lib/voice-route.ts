/** Checks on a push-to-talk request at the web server (#61), before anything is forwarded. Pure, tested in Node. */

/** MAX_BODY_BYTES of the platform's voice adapter: 30 s of 16 kHz mono 16-bit audio plus slack. */
export const VOICE_MAX_BYTES = 1_100_000;

/** The status to answer with, or null when the request may be forwarded. */
export function voiceRequestProblem(request: Request): number | null {
  const origin = request.headers.get("origin");
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  if (origin) {
    let originHost: string;
    try {
      originHost = new URL(origin).host;
    } catch {
      return 403;
    }
    if (!host || originHost !== host) return 403;
  }
  if (!request.headers.get("x-voice-consent")) return 428;
  const type = (request.headers.get("content-type") ?? "").split(";")[0].trim().toLowerCase();
  if (type !== "audio/wav") return 415;
  const length = request.headers.get("content-length");
  if (length !== null && (!/^\d+$/.test(length) || Number(length) > VOICE_MAX_BYTES)) return 413;
  return null;
}
