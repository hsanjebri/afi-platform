/** The session key that remembers the voice notice was accepted, shared by the dock and the mic. */
export const VOICE_CONSENT_KEY = "afi_voice_consent";

type ConsentStorage = Pick<Storage, "getItem" | "setItem">;

/** True when the person accepted the voice notice in this session; false when unknown or storage is unavailable. */
export function hasVoiceConsent(storage: ConsentStorage): boolean {
  try {
    return storage.getItem(VOICE_CONSENT_KEY) === "granted";
  } catch {
    return false;
  }
}

/** Records the consent; false when storage refused (private mode, quota), so the caller can keep it in memory. */
export function grantVoiceConsent(storage: ConsentStorage): boolean {
  try {
    storage.setItem(VOICE_CONSENT_KEY, "granted");
    return true;
  } catch {
    return false;
  }
}
