import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
const apiPost = vi.fn();
vi.mock("@/lib/api", () => ({ apiPost: (...args: unknown[]) => apiPost(...args) }));
const redirect = vi.fn((to: string) => {
  throw new Error(`REDIRECT:${to}`);
});
vi.mock("next/navigation", () => ({ redirect: (to: string) => redirect(to) }));

import { accept } from "@/app/[locale]/invitation/actions";
import { InvitationForm, nextToken, tokenFromHash } from "@/app/[locale]/invitation/invitation-form";
import type { AppLocale } from "@/i18n/routing";
import { intlLocale } from "@/lib/format";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const TOKEN = "abcdefghij0123456789_-ABCDEFGH";
const catalogues = { fr, ar } as const;

describe("tokenFromHash", () => {
  it("accepts a fragment with or without the leading #", () => {
    expect(tokenFromHash(`#${TOKEN}`)).toBe(TOKEN);
    expect(tokenFromHash(TOKEN)).toBe(TOKEN);
  });
  it("refuses empty, bare #, too short, too long, bad characters and a second #", () => {
    expect(tokenFromHash("")).toBeNull();
    expect(tokenFromHash("#")).toBeNull();
    expect(tokenFromHash(`#${"a".repeat(19)}`)).toBeNull();
    expect(tokenFromHash(`#${"a".repeat(20)}`)).not.toBeNull();
    expect(tokenFromHash(`#${"a".repeat(200)}`)).not.toBeNull();
    expect(tokenFromHash(`#${"a".repeat(201)}`)).toBeNull();
    expect(tokenFromHash(`#${TOKEN}!`)).toBeNull();
    expect(tokenFromHash(`#${TOKEN} x`)).toBeNull();
    expect(tokenFromHash(`#${TOKEN}#${TOKEN}`)).toBeNull();
    expect(tokenFromHash(`##${TOKEN}`)).toBeNull();
  });
});

describe("nextToken", () => {
  it("keeps the token through Strict Mode's second effect run, when the hash is already gone", () => {
    let token: string | null = null;
    token = nextToken(token, `#${TOKEN}`);
    token = nextToken(token, "");
    expect(token).toBe(TOKEN);
  });
  it("never replaces a token that is already set", () => {
    expect(nextToken(TOKEN, `#${"z".repeat(30)}`)).toBe(TOKEN);
    expect(nextToken(TOKEN, "")).toBe(TOKEN);
  });
  it("stays null while no valid fragment was seen", () => {
    expect(nextToken(null, "")).toBeNull();
    expect(nextToken(null, "#short")).toBeNull();
  });
});

function form(entries: Record<string, string>): FormData {
  const f = new FormData();
  for (const [k, v] of Object.entries(entries)) f.set(k, v);
  return f;
}
const GOOD = { token: TOKEN, display_name: "Test Person", password: "correct horse battery", password_confirm: "correct horse battery", locale: "ar" };

describe("accept", () => {
  beforeEach(() => {
    apiPost.mockReset();
    redirect.mockClear();
  });

  it("answers missingToken without calling the API", async () => {
    expect(await accept({ error: null }, form({ ...GOOD, token: "" }))).toEqual({ error: "missingToken" });
    expect(apiPost).not.toHaveBeenCalled();
  });

  it("checks the two passwords before any call", async () => {
    expect(await accept({ error: null }, form({ ...GOOD, password_confirm: "other" }))).toEqual({ error: "mismatch" });
    expect(apiPost).not.toHaveBeenCalled();
  });

  it("sends exactly token, display_name and password to the accept route", async () => {
    apiPost.mockResolvedValue({ ok: false, status: 400 });
    await accept({ error: null }, form(GOOD));
    expect(apiPost).toHaveBeenCalledTimes(1);
    const [path, body] = apiPost.mock.calls[0];
    expect(path).toBe("/auth/invitations/accept");
    expect(body).toEqual({ token: TOKEN, display_name: "Test Person", password: "correct horse battery" });
    expect(Object.keys(body as object).sort()).toEqual(["display_name", "password", "token"]);
  });

  it("redirects to sign-in with the notice on 201", async () => {
    apiPost.mockResolvedValue({ ok: true, data: {} });
    await expect(accept({ error: null }, form(GOOD))).rejects.toThrow("REDIRECT:/ar/sign-in?invited=1");
  });

  it("falls back to the default locale for an unknown one", async () => {
    apiPost.mockResolvedValue({ ok: true, data: {} });
    await expect(accept({ error: null }, form({ ...GOOD, locale: "xx" }))).rejects.toThrow(
      "REDIRECT:/fr/sign-in?invited=1",
    );
  });

  it.each([
    [400, "expired"],
    [422, "invalidInput"],
    [409, "exists"],
    [500, "unavailable"],
    [0, "unavailable"],
  ])("maps status %i to %s and returns neither token nor password", async (status, error) => {
    apiPost.mockResolvedValue({ ok: false, status });
    const state = await accept({ error: null }, form(GOOD));
    expect(state).toEqual({ error });
    expect(JSON.stringify(state)).not.toContain(TOKEN);
  });
});

describe("InvitationForm (first render)", () => {
  function render(locale: AppLocale): string {
    return renderToStaticMarkup(
      <NextIntlClientProvider locale={intlLocale(locale)} messages={catalogues[locale] as never}>
        <InvitationForm locale={locale} />
      </NextIntlClientProvider>,
    );
  }

  it.each(["fr", "ar"] as const)("shows fields, hidden inputs, missingToken and a disabled submit in %s", (locale) => {
    const html = render(locale);
    const m = catalogues[locale].invitation;
    expect(html).toContain('name="display_name"');
    expect(html).toContain('name="password"');
    expect(html).toContain('name="password_confirm"');
    expect(html.match(/autoComplete="new-password"|autocomplete="new-password"/gi)).toHaveLength(2);
    expect(html).toMatch(/type="hidden"[^>]*name="token"[^>]*value=""|name="token"[^>]*value=""/);
    expect(html).toContain(`value="${locale}"`);
    expect(html).toContain(m.missingToken.replace(/'/g, "&#x27;"));
    expect(html).toContain(m.displayName);
    expect(html).toMatch(/<button[^>]*disabled/);
  });
});

describe("invitation page", () => {
  it("carries the marker the smoke checks, around the translated title", async () => {
    const { readFileSync } = await import("node:fs");
    const source = readFileSync("app/[locale]/invitation/page.tsx", "utf8");
    expect(source).toContain('data-testid="invitation-page"');
    expect(source).toContain('t("invitation.title")');
  });
});
