import { AuthUnavailable, type AuthBackend, type LoginResult } from "./types";
import { parseUser } from "./user";

type Fetch = typeof fetch;

/**
 * Identity's HTTP routes, as planned in #7: POST /auth/login sets an HttpOnly session cookie,
 * GET /auth/me returns the session user, POST /auth/logout ends the session. The Next.js server
 * keeps the token in its own HttpOnly cookie and forwards it to the API; the browser never reads it.
 */
export function apiBackend(apiUrl: string, cookieName: string, fetchImpl: Fetch = fetch): AuthBackend {
  const base = apiUrl.replace(/\/+$/, "");

  async function call(path: string, init: RequestInit): Promise<Response> {
    try {
      return await fetchImpl(`${base}${path}`, { ...init, cache: "no-store", redirect: "manual" });
    } catch {
      throw new AuthUnavailable(`identity unreachable at ${path}`);
    }
  }

  function tokenFrom(res: Response): string | null {
    for (const line of res.headers.getSetCookie()) {
      const [pair] = line.split(";");
      const eq = pair.indexOf("=");
      if (eq > 0 && pair.slice(0, eq).trim() === cookieName) {
        const value = pair.slice(eq + 1).trim();
        return value || null;
      }
    }
    return null;
  }

  async function me(token: string) {
    const res = await call("/auth/me", { headers: { cookie: `${cookieName}=${token}` } });
    if (res.status === 401 || res.status === 403) return null;
    if (!res.ok) throw new AuthUnavailable(`/auth/me answered ${res.status}`);
    return parseUser(await res.json().catch(() => null));
  }

  return {
    async login(email, password): Promise<LoginResult> {
      let res: Response;
      try {
        res = await call("/auth/login", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ email, password }),
        });
      } catch {
        return { kind: "unavailable" };
      }
      if ([400, 401, 403, 422].includes(res.status)) return { kind: "invalid" };
      if (!res.ok) return { kind: "unavailable" };
      const token = tokenFrom(res);
      if (!token) return { kind: "unavailable" };
      try {
        const user = parseUser(await res.json().catch(() => null)) ?? (await me(token));
        return user ? { kind: "ok", token, user } : { kind: "invalid" };
      } catch {
        return { kind: "unavailable" };
      }
    },
    me,
    async logout(token) {
      await call("/auth/logout", { method: "POST", headers: { cookie: `${cookieName}=${token}` } }).catch(
        () => undefined,
      );
    },
  };
}
