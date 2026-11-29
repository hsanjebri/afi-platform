import { describe, expect, it } from "vitest";

import { COPY, errorKey, isRtl, resolveLang, t, textDirection, type CopyKey, type ScreenError } from "../lib/copy";

const ARABIC = /[؀-ۿ]/;
// the keys the plan (U4) names; the screen adds a few more of its own
const PLAN_KEYS = ["start", "consentTitle", "consentBody", "consentAccept", "listening", "transcriptHeard", "send",
  "cancel", "handsFree", "handsFreeOn", "handsFreeOff", "voiceHeard", "heardBeforeSend", "simulated", "modelWritten",
  "codeWritten", "errorConsent", "errorRateLimit", "errorTooLong", "errorAudio", "errorUnavailable", "errorNetwork",
  "errorInvalid", "retry", "forget", "settings", "language", "apiMissing", "candidates", "noAudio", "appName"];
const placeholders = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort();

describe("COPY", () => {
  it("has the same keys in French and Arabic", () => {
    expect(Object.keys(COPY.ar).sort()).toEqual(Object.keys(COPY.fr).sort());
    for (const key of PLAN_KEYS) expect(COPY.fr, key).toHaveProperty(key);
  });

  it("has no empty string", () => {
    for (const lang of ["fr", "ar"] as const) {
      for (const [key, value] of Object.entries(COPY[lang])) {
        expect(value.trim(), `${lang}.${key}`).not.toBe("");
      }
    }
  });

  it("writes Arabic in Arabic letters and French without any", () => {
    for (const [key, value] of Object.entries(COPY.ar)) expect(value, `ar.${key}`).toMatch(ARABIC);
    for (const [key, value] of Object.entries(COPY.fr)) expect(value, `fr.${key}`).not.toMatch(ARABIC);
  });

  it("fills the same placeholders in both languages", () => {
    for (const key of Object.keys(COPY.fr) as CopyKey[]) {
      expect(placeholders(COPY.ar[key]), key).toEqual(placeholders(COPY.fr[key]));
    }
  });

  it("labels the simulated flag « simulé » in French and in Arabic", () => {
    expect(COPY.fr.simulated).toBe("« simulé »");
    expect(COPY.ar.simulated).toContain("محاكاة");
  });
});

describe("t", () => {
  it("fills {text} and {n}", () => {
    expect(t("fr", "transcriptHeard", { text: "un terrain" })).toBe("J’ai compris : « un terrain »");
    expect(t("ar", "candidates", { n: 3 })).toContain("3");
    expect(t("fr", "candidates", { n: 0 })).toBe("0 lots correspondent à votre demande.");
    expect(t("fr", "handsFreeOn", { n: 3 })).toContain("3 s");
  });

  it("leaves a placeholder visible when its value is missing, and does not touch other text", () => {
    expect(t("fr", "candidates")).toContain("{n}");
    expect(t("fr", "send")).toBe("Envoyer");
  });

  it("does not interpret `$` in a value", () => {
    expect(t("fr", "transcriptHeard", { text: "$& $1" })).toBe("J’ai compris : « $& $1 »");
  });
});

describe("isRtl", () => {
  it("is true only for Arabic", () => {
    expect(isRtl("ar")).toBe(true);
    expect(isRtl("fr")).toBe(false);
  });
});

describe("errorKey", () => {
  it("words every error the screen can show, and server errors read as unavailable", () => {
    const all: ScreenError[] = ["network", "invalid", "consent", "rate_limit", "too_long", "unsupported_audio",
      "unavailable", "server", "permission", "config", "nothing_heard"];
    expect(all.map(errorKey)).toEqual(["errorNetwork", "errorInvalid", "errorConsent", "errorRateLimit",
      "errorTooLong", "errorAudio", "errorUnavailable", "errorUnavailable", "errorPermission", "apiMissing", "nothingHeard"]);
    for (const error of all) {
      expect(COPY.fr[errorKey(error)].trim()).not.toBe("");
      expect(COPY.ar[errorKey(error)].trim()).not.toBe("");
    }
  });
});

describe("resolveLang", () => {
  it("prefers the saved choice, then an Arabic phone, then French", () => {
    expect(resolveLang("ar", "fr")).toBe("ar");
    expect(resolveLang("fr", "ar")).toBe("fr");
    expect(resolveLang(null, "ar")).toBe("ar");
    expect(resolveLang(null, "fr")).toBe("fr");
    expect(resolveLang(null, "en")).toBe("fr");
    expect(resolveLang("xx", null)).toBe("fr");
  });
});

describe("textDirection", () => {
  it("is right to left, right aligned, for Arabic only", () => {
    expect(textDirection("ar")).toEqual({ writingDirection: "rtl", textAlign: "right" });
    expect(textDirection("fr")).toEqual({ writingDirection: "ltr", textAlign: "left" });
  });
});
