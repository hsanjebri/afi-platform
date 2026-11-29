import { beforeEach, describe, expect, it, vi } from "vitest";

const jar = vi.hoisted(() => ({ values: new Map<string, string>(), set: vi.fn(), delete: vi.fn() }));
const auth = vi.hoisted(() => ({
  login: vi.fn(),
  verifyCode: vi.fn(),
  enrolment: vi.fn(),
  confirmEnrolment: vi.fn(),
  me: vi.fn(),
  logout: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("@/lib/session", () => ({ backend: () => auth }));
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (jar.values.has(name) ? { value: jar.values.get(name) } : undefined),
    set: jar.set,
    delete: jar.delete,
  }),
}));
vi.mock("next/navigation", () => ({
  redirect: (url: string) => {
    throw new Error(`REDIRECT:${url}`);
  },
}));

import { confirmEnrolment, signIn, verifyCode } from "@/app/[locale]/sign-in/actions";

const USER = { id: "u1", display_name: "Admin", email: "admin@example.test", roles: ["super_admin"] };

function form(entries: Record<string, string>): FormData {
  const f = new FormData();
  for (const [k, v] of Object.entries(entries)) f.set(k, v);
  return f;
}

const INITIAL = { error: null } as const;

beforeEach(() => {
  jar.values.clear();
  jar.set.mockClear();
  jar.delete.mockClear();
  for (const fn of Object.values(auth)) fn.mockReset();
  vi.useRealTimers();
});

describe("signIn with a challenge", () => {
  const credentials = { email: "admin@example.test", password: "pw", locale: "fr" };

  it("sets the challenge cookie and goes to the code page", async () => {
    const expiresAt = new Date(Date.now() + 300_000).toISOString();
    auth.login.mockResolvedValue({ kind: "challenge", step: "code", challenge: "chal", expiresAt });
    await expect(signIn(INITIAL, form(credentials))).rejects.toThrow("REDIRECT:/fr/sign-in/code");
    const [name, value, options] = jar.set.mock.calls[0];
    expect(name).toBe("afi_web_challenge");
    expect(value).toBe("chal");
    expect(options).toMatchObject({ httpOnly: true, sameSite: "lax", path: "/" });
    expect(options.maxAge).toBeGreaterThan(290);
    expect(options.maxAge).toBeLessThanOrEqual(300);
    expect(jar.set.mock.calls.some(([n]) => n === "afi_web_session")).toBe(false);
  });

  it("goes to the enrolment page and keeps next", async () => {
    auth.login.mockResolvedValue({ kind: "challenge", step: "enrol", challenge: "chal", expiresAt: "2000-01-01T00:00:00Z" });
    await expect(signIn(INITIAL, form({ ...credentials, next: "/fr/admin" }))).rejects.toThrow(
      "REDIRECT:/fr/sign-in/enrol?next=%2Ffr%2Fadmin",
    );
    expect(jar.set.mock.calls[0][2].maxAge).toBe(1);
  });

  it("floors the challenge Max-Age at one second when under a second remains", async () => {
    const expiresAt = new Date(Date.now() + 500).toISOString();
    auth.login.mockResolvedValue({ kind: "challenge", step: "code", challenge: "chal", expiresAt });
    await expect(signIn(INITIAL, form(credentials))).rejects.toThrow("REDIRECT:/fr/sign-in/code");
    expect(jar.set.mock.calls[0][2].maxAge).toBe(1);
  });

  it("gives Max-Age 1 for an unparsable expires_at", async () => {
    auth.login.mockResolvedValue({ kind: "challenge", step: "code", challenge: "chal", expiresAt: "not a date" });
    await expect(signIn(INITIAL, form(credentials))).rejects.toThrow("REDIRECT:/fr/sign-in/code");
    expect(jar.set.mock.calls[0][2].maxAge).toBe(1);
  });

  it("still reports invalid and unavailable", async () => {
    auth.login.mockResolvedValue({ kind: "invalid" });
    expect(await signIn(INITIAL, form(credentials))).toEqual({ error: "invalid" });
    auth.login.mockResolvedValue({ kind: "unavailable" });
    expect(await signIn(INITIAL, form(credentials))).toEqual({ error: "unavailable" });
  });
});

describe.each([
  ["verifyCode", verifyCode, auth.verifyCode],
  ["confirmEnrolment", confirmEnrolment, auth.confirmEnrolment],
])("%s", (_name, action, backendCall) => {
  it("without the challenge cookie is challengeExpired", async () => {
    expect(await action(INITIAL, form({ code: "123456", locale: "fr" }))).toEqual({ error: "challengeExpired" });
    expect(backendCall).not.toHaveBeenCalled();
  });

  it("ok sets the session, drops the challenge and lands on the admin area", async () => {
    jar.values.set("afi_web_challenge", "chal");
    backendCall.mockResolvedValue({ kind: "ok", token: "tok", user: USER });
    await expect(action(INITIAL, form({ code: "123456", locale: "fr" }))).rejects.toThrow("REDIRECT:/fr/admin");
    expect(backendCall).toHaveBeenCalledWith("chal", "123456");
    expect(jar.set).toHaveBeenCalledWith("afi_web_session", "tok", expect.objectContaining({ httpOnly: true }));
    expect(jar.delete).toHaveBeenCalledWith("afi_web_challenge");
  });

  it("invalid is codeInvalid and keeps the challenge", async () => {
    jar.values.set("afi_web_challenge", "chal");
    backendCall.mockResolvedValue({ kind: "invalid" });
    expect(await action(INITIAL, form({ code: "000000", locale: "fr" }))).toEqual({ error: "codeInvalid" });
    expect(jar.delete).not.toHaveBeenCalled();
  });

  it("unavailable is unavailable", async () => {
    jar.values.set("afi_web_challenge", "chal");
    backendCall.mockResolvedValue({ kind: "unavailable" });
    expect(await action(INITIAL, form({ code: "000000", locale: "fr" }))).toEqual({ error: "unavailable" });
  });
});
