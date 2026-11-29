import { describe, expect, it } from "vitest";

import { COPY, isRtl, t, type CopyKey } from "../lib/copy";

const ARABIC = /[؀-ۿ]/;
const placeholders = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort();

describe("COPY", () => {
  it("has the same keys in French and Arabic", () => {
    expect(Object.keys(COPY.ar).sort()).toEqual(Object.keys(COPY.fr).sort());
    expect(Object.keys(COPY.fr)).toHaveLength(31);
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
