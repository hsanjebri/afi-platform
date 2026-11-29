/** Base64 to bytes for the spoken reply's audio. Pure, so it is tested in Node (React Native has no `atob` to lean on). */
import { toByteArray } from "base64-js";

const BASE64 = /^[A-Za-z0-9+/]*={0,2}$/;

/** The bytes of a base64 text; `null` for an empty text, a character outside the alphabet or a bad length or padding. */
export function decodeBase64(text: string): Uint8Array | null {
  if (text === "" || text.length % 4 !== 0 || !BASE64.test(text)) return null;
  return toByteArray(text);
}
