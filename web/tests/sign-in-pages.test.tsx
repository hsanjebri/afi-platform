import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const jar = vi.hoisted(() => ({ values: new Map<string, string>() }));
const state = vi.hoisted(() => ({ locale: "fr" }));
const auth = vi.hoisted(() => ({ enrolment: vi.fn() }));

vi.mock("server-only", () => ({}));
vi.mock("@/lib/session", () => ({ backend: () => auth }));
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (jar.values.has(name) ? { value: jar.values.get(name) } : undefined),
  }),
}));
vi.mock("next/navigation", () => ({
  redirect: (url: string) => {
    throw new Error(`REDIRECT:${url}`);
  },
}));
vi.mock("next-intl/server", () => ({
  getLocale: async () => state.locale,
  getTranslations: async (namespace?: string) => (key: string) => (namespace ? `${namespace}.${key}` : key),
}));
vi.mock("@/components/locale-switcher", () => ({ LocaleSwitcher: () => null }));
vi.mock("@/app/[locale]/sign-in/code-form", () => ({ CodeForm: () => <form data-testid="code-form" /> }));
vi.mock("@/app/[locale]/sign-in/actions", () => ({ verifyCode: vi.fn(), confirmEnrolment: vi.fn() }));

import SignInCodePage from "@/app/[locale]/sign-in/code/page";
import SignInEnrolPage from "@/app/[locale]/sign-in/enrol/page";
import { AuthUnavailable } from "@/lib/auth";

const props = (query: Record<string, string> = {}) => ({ searchParams: Promise.resolve(query) }) as never;

beforeEach(() => {
  jar.values.clear();
  auth.enrolment.mockReset();
  state.locale = "fr";
});

describe.each([
  ["code", SignInCodePage],
  ["enrol", SignInEnrolPage],
])("sign-in %s page without a challenge cookie", (_name, Page) => {
  it("redirects to the sign-in page of the locale", async () => {
    await expect(Page(props())).rejects.toThrow("REDIRECT:/fr/sign-in");
    state.locale = "ar";
    await expect(Page(props())).rejects.toThrow("REDIRECT:/ar/sign-in");
  });
  it("falls back to the default locale when the locale is unknown", async () => {
    state.locale = "xx";
    await expect(Page(props())).rejects.toThrow(/^REDIRECT:\/(fr|ar)\/sign-in$/);
  });
});

describe("sign-in code page", () => {
  it("renders the form when the challenge cookie is present", async () => {
    jar.values.set("afi_web_challenge", "chal");
    const html = renderToStaticMarkup(await SignInCodePage(props()));
    expect(html).toContain("signIn.codeTitle");
    expect(html).toContain('data-testid="code-form"');
  });
});

describe("sign-in enrol page", () => {
  const enrolment = {
    secret: "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
    otpauthUri: "otpauth://totp/Rassed:admin%40example.test?secret=JBSWY3DPEHPK3PXP&issuer=Rassed",
    account: "admin@example.test",
    issuer: "Rassed",
  };

  it("shows the key in groups of four, left to right, with the otpauth link", async () => {
    jar.values.set("afi_web_challenge", "chal");
    auth.enrolment.mockResolvedValue(enrolment);
    const html = renderToStaticMarkup(await SignInEnrolPage(props()));
    expect(auth.enrolment).toHaveBeenCalledWith("chal");
    expect(html).toContain('dir="ltr"');
    expect(html).toContain("JBSW Y3DP EHPK 3PXP JBSW Y3DP EHPK 3PXP");
    expect(html).not.toContain(enrolment.secret);
    expect(html).toContain(`href="${enrolment.otpauthUri.replace(/&/g, "&amp;")}"`);
    expect(html).toContain('data-testid="code-form"');
  });

  it("keeps a trailing group shorter than four", async () => {
    jar.values.set("afi_web_challenge", "chal");
    auth.enrolment.mockResolvedValue({ ...enrolment, secret: "ABCDEFGHIJ" });
    expect(renderToStaticMarkup(await SignInEnrolPage(props()))).toContain("ABCD EFGH IJ");
  });

  it("redirects to sign-in when there is no enrolment", async () => {
    jar.values.set("afi_web_challenge", "chal");
    auth.enrolment.mockResolvedValue(null);
    await expect(SignInEnrolPage(props())).rejects.toThrow("REDIRECT:/fr/sign-in");
  });

  it("renders the notice when the backend is unavailable", async () => {
    jar.values.set("afi_web_challenge", "chal");
    auth.enrolment.mockRejectedValue(new AuthUnavailable());
    const html = renderToStaticMarkup(await SignInEnrolPage(props()));
    expect(html).toContain("shell.unavailableTitle");
    expect(html).toContain("signIn.authenticatorUnavailable");
    expect(html).not.toContain('data-testid="code-form"');
  });

  it("rethrows any other error", async () => {
    jar.values.set("afi_web_challenge", "chal");
    auth.enrolment.mockRejectedValue(new Error("boom"));
    await expect(SignInEnrolPage(props())).rejects.toThrow("boom");
  });
});
