import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import { routing } from "@/i18n/routing";
import { AREAS } from "@/lib/access";
import { direction } from "@/lib/locale";
import { ROLES } from "@/lib/roles";

type Tree = { [key: string]: string | Tree };

function leaves(tree: Tree, prefix = ""): Map<string, string> {
  const out = new Map<string, string>();
  for (const [key, value] of Object.entries(tree)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (typeof value === "string") out.set(path, value);
    else for (const [k, v] of leaves(value, path)) out.set(k, v);
  }
  return out;
}

const catalogues = { fr: leaves(fr), ar: leaves(ar) };

describe("locales", () => {
  it("French is the default, with Arabic, English, German and Turkish", () => {
    expect(routing.defaultLocale).toBe("fr");
    expect([...routing.locales]).toEqual(["fr", "ar", "en", "de", "tr"]);
  });

  it("Arabic is right-to-left, French left-to-right", () => {
    expect(direction("ar")).toBe("rtl");
    expect(direction("fr")).toBe("ltr");
    for (const locale of ["en", "de", "tr"] as const) expect(direction(locale)).toBe("ltr");
  });
});

describe("message catalogues", () => {
  it("French and Arabic have the same keys", () => {
    expect([...catalogues.ar.keys()].sort()).toEqual([...catalogues.fr.keys()].sort());
  });

  it("no message is empty", () => {
    for (const [locale, messages] of Object.entries(catalogues))
      for (const [key, value] of messages) expect(value.trim(), `${locale}:${key}`).not.toBe("");
  });

  it("Arabic messages are written in Arabic script", () => {
    for (const [key, value] of catalogues.ar) expect(/[؀-ۿ]/.test(value), key).toBe(true);
  });

  it("every role, area and area page has a label in both languages", () => {
    for (const messages of Object.values(catalogues)) {
      for (const role of ROLES) expect(messages.has(`roles.${role}`), role).toBe(true);
      for (const area of AREAS) {
        expect(messages.has(`areas.${area}`), area).toBe(true);
        expect(messages.has(`pages.${area}`), area).toBe(true);
        expect(messages.has(`areaHints.${area}`), area).toBe(true);
      }
    }
  });

  it("every sign-in error code has a message", () => {
    for (const code of ["invalid", "unavailable", "codeInvalid", "challengeExpired", "authenticatorUnavailable"])
      for (const messages of Object.values(catalogues)) expect(messages.has(`signIn.${code}`)).toBe(true);
  });
});

describe("roles", () => {
  it("match the Role list of identity's contract", () => {
    const path = fileURLToPath(new URL("../../platform/modules/identity/contract.py", import.meta.url));
    const source = readFileSync(path, "utf8");
    const literal = /Role = Literal\[([^\]]*)\]/.exec(source);
    expect(literal, "Role = Literal[...] not found in contract.py").not.toBeNull();
    const roles = [...literal![1].matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);
    expect([...ROLES]).toEqual(roles);
  });
});

describe("sign-in outcomes and invitation errors", () => {
  it("every SignInOutcome of identity's contract has an admin label in both languages", () => {
    const path = fileURLToPath(new URL("../../platform/modules/identity/contract.py", import.meta.url));
    const source = readFileSync(path, "utf8");
    const literal = /SignInOutcome = Literal\[([^\]]*)\]/.exec(source);
    expect(literal, "SignInOutcome = Literal[...] not found in contract.py").not.toBeNull();
    const outcomes = [...literal![1].matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);
    expect(outcomes.length).toBeGreaterThan(0);
    for (const messages of Object.values(catalogues))
      for (const outcome of outcomes) expect(messages.has(`admin.outcomes.${outcome}`), outcome).toBe(true);
  });

  it("every invitation error code has a message", () => {
    const codes = ["missingToken", "expired", "mismatch", "invalidInput", "exists", "unavailable"];
    for (const messages of Object.values(catalogues))
      for (const code of codes) expect(messages.has(`invitation.${code}`), code).toBe(true);
  });
});
