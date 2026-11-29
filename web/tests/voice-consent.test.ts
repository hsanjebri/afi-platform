import { describe, expect, it } from "vitest";
import { VOICE_CONSENT_KEY, grantVoiceConsent, hasVoiceConsent } from "@/lib/voice-consent";

function memoryStorage() {
  const data = new Map<string, string>();
  return { getItem: (k: string) => data.get(k) ?? null, setItem: (k: string, v: string) => void data.set(k, v) };
}
const throwing = {
  getItem: () => {
    throw new Error("denied");
  },
  setItem: () => {
    throw new Error("denied");
  },
};

describe("voice consent", () => {
  it("uses the key the dock and the mic have always used", () => {
    expect(VOICE_CONSENT_KEY).toBe("afi_voice_consent");
  });

  it("is false before anything is granted", () => {
    expect(hasVoiceConsent(memoryStorage())).toBe(false);
  });

  it("reads back what was granted", () => {
    const storage = memoryStorage();
    expect(grantVoiceConsent(storage)).toBe(true);
    expect(storage.getItem(VOICE_CONSENT_KEY)).toBe("granted");
    expect(hasVoiceConsent(storage)).toBe(true);
  });

  it("is false, without throwing, when the storage throws", () => {
    expect(hasVoiceConsent(throwing)).toBe(false);
    expect(grantVoiceConsent(throwing)).toBe(false);
  });
});
