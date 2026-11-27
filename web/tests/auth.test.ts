import { describe, expect, it, vi } from "vitest";
import { authBackend, AuthUnavailable } from "@/lib/auth";
import { apiBackend } from "@/lib/auth/api";
import { devBackend } from "@/lib/auth/dev";
import { parseUser } from "@/lib/auth/user";

const USER = { id: "u1", display_name: "Test", email: "t@afi.test", roles: ["director_general"], active: true };

function response(status: number, body: unknown = null, setCookie: string[] = []) {
  const headers = new Headers({ "content-type": "application/json" });
  for (const c of setCookie) headers.append("set-cookie", c);
  return new Response(body === null ? null : JSON.stringify(body), { status, headers });
}

describe("authBackend", () => {
  it("defaults to the API", () => {
    expect(authBackend({})).toBeDefined();
  });

  it("refuses the dev accounts in production", () => {
    expect(() => authBackend({ AUTH_MODE: "dev", NODE_ENV: "production" })).toThrow(/refused in production/);
  });

  it("allows the dev accounts in development", () => {
    expect(authBackend({ AUTH_MODE: "dev", NODE_ENV: "development" })).toBeDefined();
  });

  it("refuses an unknown mode", () => {
    expect(() => authBackend({ AUTH_MODE: "open" })).toThrow(/unknown AUTH_MODE/);
  });
});

describe("dev accounts", () => {
  const dev = devBackend();

  it("signs in with the dev password, e-mail case and spaces ignored", async () => {
    const result = await dev.login("  DG@afi.test ", "dev");
    expect(result.kind).toBe("ok");
    if (result.kind === "ok") {
      expect(result.user.roles).toEqual(["director_general"]);
      expect(result.user).not.toHaveProperty("password");
      expect(await dev.me(result.token)).toEqual(result.user);
    }
  });

  it("refuses a wrong password and an unknown e-mail the same way", async () => {
    expect(await dev.login("dg@afi.test", "Dev")).toEqual({ kind: "invalid" });
    expect(await dev.login("nobody@afi.test", "dev")).toEqual({ kind: "invalid" });
  });

  it("does not resolve a forged token", async () => {
    expect(await dev.me("dg@afi.test")).toBeNull();
    expect(await dev.me("dev-session:nobody@afi.test")).toBeNull();
  });
});

describe("parseUser", () => {
  it("reads a valid user", () => {
    expect(parseUser(USER)).toEqual({ id: "u1", display_name: "Test", email: "t@afi.test", roles: ["director_general"] });
  });

  it("drops unknown roles and refuses a user left with none", () => {
    expect(parseUser({ ...USER, roles: ["director_general", "king"] })?.roles).toEqual(["director_general"]);
    expect(parseUser({ ...USER, roles: ["king"] })).toBeNull();
    expect(parseUser({ ...USER, roles: [] })).toBeNull();
  });

  it("refuses an inactive user and malformed bodies", () => {
    expect(parseUser({ ...USER, active: false })).toBeNull();
    expect(parseUser(null)).toBeNull();
    expect(parseUser("x")).toBeNull();
    expect(parseUser({ ...USER, id: 1 })).toBeNull();
  });

  it("falls back to the e-mail when there is no display name", () => {
    expect(parseUser({ ...USER, display_name: "" })?.display_name).toBe("t@afi.test");
  });
});

describe("API backend", () => {
  const cookie = "afi_session=tok123; HttpOnly; Path=/; SameSite=Lax";

  it("posts the credentials and keeps the session cookie's token", async () => {
    const fetchImpl = vi.fn(async () => response(200, USER, ["other=1; Path=/", cookie]));
    const result = await apiBackend("http://api/", "afi_session", fetchImpl).login("t@afi.test", "pw");
    expect(result).toMatchObject({ kind: "ok", token: "tok123", user: { id: "u1" } });
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://api/auth/login");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ email: "t@afi.test", password: "pw" });
  });

  it("asks /auth/me when the login body has no user", async () => {
    const fetchImpl = vi
      .fn()
      .mockResolvedValueOnce(response(204, null, [cookie]))
      .mockResolvedValueOnce(response(200, USER));
    const result = await apiBackend("http://api", "afi_session", fetchImpl).login("t@afi.test", "pw");
    expect(result.kind).toBe("ok");
    const [url, init] = fetchImpl.mock.calls[1] as [string, RequestInit];
    expect(url).toBe("http://api/auth/me");
    expect((init.headers as Record<string, string>).cookie).toBe("afi_session=tok123");
  });

  it.each([400, 401, 403, 422])("treats %i as wrong credentials", async (status) => {
    const result = await apiBackend("http://api", "afi_session", async () => response(status)).login("a", "b");
    expect(result).toEqual({ kind: "invalid" });
  });

  it.each([429, 500, 503])("treats %i as the service being unavailable", async (status) => {
    const result = await apiBackend("http://api", "afi_session", async () => response(status)).login("a", "b");
    expect(result).toEqual({ kind: "unavailable" });
  });

  it("treats a network failure as unavailable", async () => {
    const result = await apiBackend("http://api", "afi_session", async () => {
      throw new TypeError("fetch failed");
    }).login("a", "b");
    expect(result).toEqual({ kind: "unavailable" });
  });

  it("treats a success without the session cookie as unavailable", async () => {
    const result = await apiBackend("http://api", "afi_session", async () => response(200, USER, ["other=1"])).login(
      "a",
      "b",
    );
    expect(result).toEqual({ kind: "unavailable" });
  });

  it("does not take a cookie whose name only starts with the session name", async () => {
    const result = await apiBackend("http://api", "afi_session", async () =>
      response(200, USER, ["afi_session_old=x"]),
    ).login("a", "b");
    expect(result).toEqual({ kind: "unavailable" });
  });

  it("me: an expired session is signed out, a failing service is an error", async () => {
    expect(await apiBackend("http://api", "afi_session", async () => response(401)).me("t")).toBeNull();
    await expect(apiBackend("http://api", "afi_session", async () => response(500)).me("t")).rejects.toBeInstanceOf(
      AuthUnavailable,
    );
  });
});
